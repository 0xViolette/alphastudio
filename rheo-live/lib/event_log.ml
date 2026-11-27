(* The event log on disk: NDJSON, one entry per line, after a header line
   naming the format version and the strategy binary that wrote it. *)

open RheoTrading
open Port

let version = 1

type header = { version : int; strategy : string }

let side_json = function Order.Buy -> `String "buy" | Sell -> `String "sell"

let entry_json = function
  | Bar_stepped (b : Bar.t) ->
      `Assoc
        [
          ( "bar",
            `Assoc
              [
                ("t", `Int (Int64.to_int b.timestamp));
                ("o", `Float b.open_);
                ("h", `Float b.high);
                ("l", `Float b.low);
                ("c", `Float b.close);
              ] );
        ]
  | Filled { fill = f; pair; opens } ->
      `Assoc
        [
          ( "fill",
            `Assoc
              [
                ("id", `String f.id);
                ("side", side_json f.side);
                ("price", `Float f.price);
                ("trigger", `Float f.trigger_price);
                ("lots", `Float f.lots);
                ("fees", `Float f.fees);
              ] );
          ("pair", `Assoc [ ("expiry", `String pair.expiry); ("strike", `Float pair.strike) ]);
          ("opens", `Bool opens);
        ]
  | Rolled { gap; expiry } -> `Assoc [ ("roll", `Assoc [ ("gap", `Float gap); ("expiry", `String expiry) ]) ]
  | Halted reason -> `Assoc [ ("halt", `String reason) ]
  | Reset -> `Assoc [ ("reset", `Bool true) ]

let entry_of_json json =
  let open Yojson.Safe.Util in
  let num j = to_number j in
  match json with
  | `Assoc [ ("bar", b) ] ->
      Bar_stepped
        {
          timestamp = Int64.of_int (to_int (member "t" b));
          open_ = num (member "o" b);
          high = num (member "h" b);
          low = num (member "l" b);
          close = num (member "c" b);
        }
  | `Assoc [ ("fill", f); ("pair", p); ("opens", o) ] ->
      Filled
        {
          fill =
            {
              id = to_string (member "id" f);
              side = (if to_string (member "side" f) = "buy" then Buy else Sell);
              price = num (member "price" f);
              trigger_price = num (member "trigger" f);
              lots = num (member "lots" f);
              fees = num (member "fees" f);
            };
          pair = { expiry = to_string (member "expiry" p); strike = num (member "strike" p) };
          opens = to_bool o;
        }
  | `Assoc [ ("roll", r) ] -> Rolled { gap = num (member "gap" r); expiry = to_string (member "expiry" r) }
  | `Assoc [ ("halt", `String reason) ] -> Halted reason
  | `Assoc [ ("reset", `Bool true) ] -> Reset
  | j -> failwith ("event log: unknown entry " ^ Yojson.Safe.to_string j)

let line json = Yojson.Safe.to_string json ^ "\n"

let header_line ~strategy =
  line (`Assoc [ ("version", `Int version); ("strategy", `String strategy) ])

let entry_line entry = line (entry_json entry)

(* Append to [path], creating it with a header first if needed. *)
let append path ~strategy entries =
  let exists = Sys.file_exists path in
  let oc = open_out_gen [ Open_append; Open_creat ] 0o644 path in
  if not exists then output_string oc (header_line ~strategy);
  List.iter (fun e -> output_string oc (entry_line e)) entries;
  close_out oc

let load path =
  let ic = open_in path in
  let lines = In_channel.input_lines ic in
  close_in ic;
  match lines with
  | [] -> failwith "event log: empty file"
  | first :: rest ->
      let open Yojson.Safe.Util in
      let h = Yojson.Safe.from_string first in
      let header = { version = to_int (member "version" h); strategy = to_string (member "strategy" h) } in
      if header.version <> version then
        failwith (Printf.sprintf "event log: version %d, expected %d" header.version version);
      (header, List.map (fun l -> entry_of_json (Yojson.Safe.from_string l)) rest)

(* Clear a halt by appending a [Reset] entry. *)
let reset path =
  let header, _ = load path in
  append path ~strategy:header.strategy [ Reset ]

(* Warmup bars: one {"bar": ...} entry per line, oldest first. *)
let load_bars path =
  let ic = open_in path in
  let lines = List.filter (( <> ) "") (In_channel.input_lines ic) in
  close_in ic;
  List.map
    (fun l ->
      match entry_of_json (Yojson.Safe.from_string l) with
      | Bar_stepped b -> b
      | _ -> failwith (path ^ ": warmup lines must be bars"))
    lines
