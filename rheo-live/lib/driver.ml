(* The I/O around the engine: a single-threaded loop over the adapter's
   socket and a clock. Every adapter line is recorded raw (ticks file), every
   log entry is appended to the event log, alerts become macOS
   notifications. *)

open RheoTrading
open Port

let ist = 19800.
let clock_period = 0.25

(* days since 1970-01-01 of a civil date (Howard Hinnant) *)
let days_from_civil y m d =
  let y = if m <= 2 then y - 1 else y in
  let era = (if y >= 0 then y else y - 399) / 400 in
  let yoe = y - (era * 400) in
  let doy = (((153 * if m > 2 then m - 3 else m + 9) + 2) / 5) + d - 1 in
  (era * 146097) + (yoe * 365) + (yoe / 4) - (yoe / 100) + doy - 719468

(* unix time of HH:MM IST on a YYYYMMDD date *)
let ist_time yyyymmdd ~hour ~minute =
  let n = int_of_string yyyymmdd in
  let days = days_from_civil (n / 10000) (n / 100 mod 100) (n mod 100) in
  Float.of_int ((days * 86400) + (hour * 3600) + (minute * 60)) -. ist

let ist_date time =
  let t = Unix.gmtime (time +. ist) in
  Printf.sprintf "%04d%02d%02d" (t.tm_year + 1900) (t.tm_mon + 1) t.tm_mday

(* the engine's settings for a session; the roll is on the front expiry *)
let config_of_session ?(stale_after = 5.) ?(roll_hour = 15) ?(roll_minute = 20) (s : Wire.session) :
    Engine.config =
  {
    expiry = s.front;
    strike_step = 100.;
    initial_balance = 3_000_000.;
    bar_seconds = 1800.;
    grace = 2.;
    stale_after;
    rolls = [ { at = ist_time s.front ~hour:roll_hour ~minute:roll_minute; expiry = s.next } ];
    execution =
      {
        lot_size = s.lot_size;
        tick = s.tick;
        limit_ticks = 2.;
        timeout = 5.;
        max_reprices = 3;
        max_completions = 3;
        costs = Costs.default_params;
      };
  }

let notify message =
  prerr_endline message;
  let quoted = Filename.quote ("display notification \"" ^ String.escaped message ^ "\" with title \"rheo-live\"") in
  ignore (Sys.command ("osascript -e " ^ quoted ^ " >/dev/null 2>&1"))

(* lines from a socket, with a timeout so the clock keeps ticking *)
let read_lines fd pending timeout =
  match Unix.select [ fd ] [] [] timeout with
  | [], _, _ -> Some []
  | _ ->
      let chunk = Bytes.create 65536 in
      let n = Unix.read fd chunk 0 (Bytes.length chunk) in
      if n = 0 then None
      else (
        Buffer.add_subbytes pending chunk 0 n;
        let text = Buffer.contents pending in
        let parts = String.split_on_char '\n' text in
        let rec split acc = function
          | [ rest ] ->
              Buffer.clear pending;
              Buffer.add_string pending rest;
              List.rev acc
          | line :: rest -> split (line :: acc) rest
          | [] -> List.rev acc
        in
        Some (split [] parts))

(* Where orders go: to the adapter's venue role, or to a simulated venue in
   this process that fills at the adapter's live quotes. *)
type venue = Adapter | Simulated of Sim_venue.t

(* the running strategy binary, as recorded in the event log header *)
let binary_identity () = Digest.to_hex (Digest.file Sys.executable_name)

(* Run the engine against the adapter at [socket] until it disconnects. The
   event log lives at [dir]/events.ndjson and raw adapter lines go to
   [dir]/ticks-YYYYMMDD.ndjson. *)
let run ?(venue = Adapter) ?warmup ~socket ~dir ~strategy ~identity () =
  if not (Sys.file_exists dir) then Sys.mkdir dir 0o755;
  let events = Filename.concat dir "events.ndjson" in
  let fd = Unix.socket PF_UNIX SOCK_STREAM 0 in
  Unix.connect fd (ADDR_UNIX socket);
  let pending = Buffer.create 65536 in
  let ticks = ref None in
  let record line =
    let oc =
      match !ticks with
      | Some oc -> oc
      | None ->
          let path = Filename.concat dir (Printf.sprintf "ticks-%s.ndjson" (ist_date (Unix.gettimeofday ()))) in
          let oc = open_out_gen [ Open_append; Open_creat ] 0o644 path in
          ticks := Some oc;
          oc
    in
    output_string oc line;
    output_char oc '\n';
    flush oc (* a killed run keeps everything it received *)
  in
  let send line = ignore (Unix.write_substring fd line 0 (String.length line)) in
  let engine = ref None in
  let start session =
    let config = config_of_session session in
    let e =
      if Sys.file_exists events then (
        let header, entries = Event_log.load events in
        if header.strategy <> identity then
          failwith
            (Printf.sprintf "%s was written by another strategy binary (%s); move it away to start fresh"
               events header.strategy);
        Engine.restore config strategy entries)
      else Engine.create config strategy
    in
    engine := Some e;
    (* a fresh log starts with the warmup bars *)
    (match warmup with
    | Some path when not (Sys.file_exists events) ->
        let bars = Event_log.load_bars path in
        Event_log.append events ~strategy:identity
          (List.filter_map (function Log entry -> Some entry | _ -> None) (Engine.warmup e bars));
        Printf.printf "warmed up on %d bars\n%!" (List.length bars)
    | _ -> ());
    e
  in
  let rec execute e commands =
    List.iter
      (fun c ->
        match c with
        | Log entry -> Event_log.append events ~strategy:identity [ entry ]
        | Alert message -> notify message
        | Bar_closed r ->
            Printf.printf "%s bar %.2f %.2f %.2f %.2f, %d fills\n%!"
              (ist_date (Int64.to_float r.bar.timestamp)) r.bar.open_ r.bar.high r.bar.low r.bar.close
              (List.length r.fills)
        | Place _ | Cancel _ | Check_margin _ | Request_positions -> (
            match venue with
            | Adapter -> Option.iter send (Wire.encode_command c)
            | Simulated sim -> List.iter (deliver e) (Sim_venue.command sim c)))
      commands
  (* an input to the engine, seen first by a simulated venue *)
  and deliver e input =
    let replies = match venue with Simulated sim -> Sim_venue.observe sim input | Adapter -> [] in
    execute e (Engine.handle e input);
    List.iter (deliver e) replies
  in
  let last_clock = ref 0. in
  let rec loop () =
    match read_lines fd pending clock_period with
    | None -> notify "adapter disconnected"
    | Some lines ->
        List.iter
          (fun line ->
            if line <> "" then (
              record line;
              match (Wire.decode line, !engine) with
              | Session s, None -> ignore (start s)
              | Session _, Some _ -> ()
              | Input i, Some e -> deliver e i
              | Input _, None -> failwith "adapter sent data before its session"))
          lines;
        let now = Unix.gettimeofday () in
        (match !engine with
        | Some e when now -. !last_clock >= clock_period ->
            last_clock := now;
            deliver e (Clock now)
        | _ -> ());
        loop ()
  in
  Fun.protect ~finally:(fun () -> Option.iter close_out !ticks) loop

(* A recorded ticks file: the session and every input after it. *)
let load_recording path =
  let ic = open_in path in
  let lines = List.filter (( <> ) "") (In_channel.input_lines ic) in
  close_in ic;
  let messages = List.map Wire.decode lines in
  match messages with
  | Session s :: rest -> (s, List.filter_map (function Wire.Input i -> Some i | Session _ -> None) rest)
  | _ -> failwith (path ^ ": does not start with a session message")

(* Parity on a recording: bars are closed by the recorded times, as the
   driver's clock would have. *)
let parity_of_recording strategy path =
  let session, inputs = load_recording path in
  let config = { (config_of_session ~stale_after:Float.infinity session) with rolls = [] } in
  let clocked =
    List.concat_map
      (fun i ->
        match i with
        | Quote { time; _ } | Index { time; _ } -> [ Clock time; i ]
        | _ -> [ i ])
      inputs
  in
  let last = List.fold_left (fun acc i -> match i with Quote { time; _ } | Index { time; _ } -> Float.max acc time | _ -> acc) 0. inputs in
  Parity.run config strategy (clocked @ [ Clock (last +. 3600.) ])
