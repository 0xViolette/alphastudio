(* Entry point of every strategy executable: [<strategy> backtest ...] runs
   the stdin-to-CSV backtest; [<strategy> live ...] runs the live engine. *)

let usage name =
  Printf.sprintf
    "usage: %s backtest [options]   (see %s backtest --help)\n\
    \       %s live --record-only|--paper-sim|--paper-uat [--socket PATH] [--dir DIR]\n\
    \       %s live --parity TICKS_FILE\n\
    \       %s live --reset [--dir DIR]"
    name name name name name

let live strategy args =
  let rec opt key = function
    | k :: v :: _ when k = key -> Some v
    | _ :: rest -> opt key rest
    | [] -> None
  in
  let socket = Option.value (opt "--socket" args) ~default:"/tmp/rheo-nubra.sock" in
  let dir = Option.value (opt "--dir" args) ~default:"live" in
  match opt "--parity" args with
  | Some path -> (
      let r = RheoLive.Driver.parity_of_recording strategy path in
      Printf.printf "%d bars, %d live fills, %d backtest fills\n" (List.length r.bars)
        (List.length r.live) (List.length r.backtest);
      List.iter (Printf.printf "alert: %s\n") r.alerts;
      match RheoLive.Parity.first_difference (r.live, r.backtest) with
      | None -> print_endline "parity: all fills agree"
      | Some (l, b) ->
          Printf.printf "parity: first difference\n  live:     %s\n  backtest: %s\n" l b;
          exit 1)
  | None when List.mem "--record-only" args ->
      (* no strategy: bars are built and logged, nothing is traded *)
      RheoLive.Driver.run ~socket ~dir ~strategy:(fun _ -> ()) ~identity:"record-only" ()
  | None when List.mem "--paper-sim" args ->
      (* the strategy trades against a simulated venue at live quotes *)
      RheoLive.Driver.run ~venue:(Simulated (RheoLive.Sim_venue.create ())) ?warmup:(opt "--warmup" args)
        ~socket ~dir ~strategy
        ~identity:(RheoLive.Driver.binary_identity ()) ()
  | None when List.mem "--paper-uat" args ->
      (* the strategy trades through the adapter's venue role (Nubra UAT) *)
      RheoLive.Driver.run ~venue:Adapter ?warmup:(opt "--warmup" args) ~socket ~dir ~strategy
        ~identity:(RheoLive.Driver.binary_identity ()) ()
  | None when List.mem "--reset" args ->
      let events = Filename.concat dir "events.ndjson" in
      if not (Sys.file_exists events) then (
        Printf.eprintf "reset: no event log at %s\n" events;
        exit 1);
      RheoLive.Event_log.reset events;
      print_endline "halt cleared"
  | None ->
      prerr_endline "live: real venues come with tickets 07 and 08";
      exit 2

let backtest strategy argv =
  RheoBacktest.Backtest.run_cli (RheoBacktest.Cli.parse argv) strategy

let run (strategy : RheoTrading.Strategy.t) =
  let name = Filename.basename Sys.argv.(0) in
  (* the subcommand stands in for argv.(0), so the parsers see their own args *)
  let rest () = Array.sub Sys.argv 1 (Array.length Sys.argv - 1) in
  match Array.to_list Sys.argv with
  | _ :: "backtest" :: _ -> backtest strategy (rest ())
  | _ :: "live" :: args -> live strategy args
  | _ ->
      prerr_endline (usage name);
      exit 2
