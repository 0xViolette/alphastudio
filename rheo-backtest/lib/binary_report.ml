open RheoTrading

(* The backtest as a column file, for programs (protocol/results.md). *)

let action_code : Order.action -> float = function
  | Enter_long _ -> 0.
  | Enter_short _ -> 1.
  | Exit_long -> 2.
  | Exit_short -> 3.
;;

let kind_code : float Order.kind -> float * float = function
  | Market -> 0., nan
  | Limit p -> 1., p
  | Stop p -> 2., p
;;

let json_string s =
  let b = Buffer.create (String.length s + 2) in
  Buffer.add_char b '"';
  String.iter
    (function
      | '"' -> Buffer.add_string b "\\\""
      | '\\' -> Buffer.add_string b "\\\\"
      | c when Char.code c < 0x20 ->
        Printf.bprintf b "\\u%04x" (Char.code c)
      | c -> Buffer.add_char b c)
    s;
  Buffer.add_char b '"';
  Buffer.contents b
;;

(* Write named float64 columns and JSON metadata as a column file. *)
let write_columns out ~meta (columns : (string * float array) list) =
  let header =
    Printf.sprintf
      {|{"columns":[%s],"meta":%s}|}
      (String.concat
         ","
         (List.map
            (fun (name, values) ->
               Printf.sprintf
                 {|{"name":%s,"length":%d}|}
                 (json_string name)
                 (Array.length values))
            columns))
      meta
  in
  (* pad so that the columns after the 12-byte prefix start 8-byte aligned *)
  let header =
    header
    ^ String.make
        ((8 - ((12 + String.length header) mod 8)) mod 8)
        ' '
  in
  output_string out "RHEOCOL1";
  let length = Bytes.create 4 in
  Bytes.set_int32_le length 0 (Int32.of_int (String.length header));
  output_bytes out length;
  output_string out header;
  List.iter
    (fun (_, values) ->
       let bytes = Bytes.create (8 * Array.length values) in
       Array.iteri
         (fun i x ->
            Bytes.set_int64_le bytes (8 * i) (Int64.bits_of_float x))
         values;
       output_bytes out bytes)
    columns
;;

let write out ~rolls ~lot_size names (reports : Bar_record.t array) =
  (* order and fill ids, interned into the string table in meta *)
  let ids = Hashtbl.create 16
  and table = ref [] in
  let id s =
    match Hashtbl.find_opt ids s with
    | Some i -> float i
    | None ->
      let i = Hashtbl.length ids in
      Hashtbl.add ids s i;
      table := s :: !table;
      float i
  in
  (* the (bar index, item) rows of a per-bar list *)
  let rows f =
    Array.concat
      (Array.to_list
         (Array.mapi
            (fun bar r ->
               Array.of_list (List.map (fun x -> bar, x) (f r)))
            reports))
  in
  let fills = rows (fun (r : Bar_record.t) -> r.fills)
  and orders = rows (fun (r : Bar_record.t) -> r.orders) in
  let bars f = Array.map f reports in
  let fill f = Array.map (fun (bar, x) -> f bar x) fills in
  let order f = Array.map (fun (bar, x) -> f bar x) orders in
  let observations =
    List.mapi
      (fun k name ->
         ( "obs." ^ name
         , bars (fun (r : Bar_record.t) ->
             Option.value
               (snd (List.nth r.observations k))
               ~default:nan) ))
      names
  in
  let columns =
    [ "time", bars (fun r -> Int64.to_float r.bar.timestamp)
    ; "open", bars (fun r -> r.bar.open_)
    ; "high", bars (fun r -> r.bar.high)
    ; "low", bars (fun r -> r.bar.low)
    ; "close", bars (fun r -> r.bar.close)
    ]
    @ observations
    @ (if rolls
       then
         [ ( "roll_gap"
           , bars (fun r -> Option.value r.roll_gap ~default:nan) )
         ]
       else [])
    @ [ "fill.bar", fill (fun bar _ -> float bar)
      ; "fill.id", fill (fun _ (f : Order.fill) -> id f.id)
      ; ( "fill.side"
        , fill (fun _ (f : Order.fill) ->
            float (Order.sign_of_side f.side)) )
      ; "fill.price", fill (fun _ (f : Order.fill) -> f.price)
      ; ( "fill.trigger"
        , fill (fun _ (f : Order.fill) -> f.trigger_price) )
      ; ( "fill.qty"
        , fill (fun _ (f : Order.fill) -> f.lots *. lot_size) )
      ; "fill.fee", fill (fun _ (f : Order.fill) -> f.fees)
      ; "order.bar", order (fun bar _ -> float bar)
      ; "order.id", order (fun _ (o : Order.request) -> id o.id)
      ; ( "order.action"
        , order (fun _ (o : Order.request) -> action_code o.action) )
      ; ( "order.kind"
        , order (fun _ (o : Order.request) -> fst (kind_code o.kind))
        )
      ; ( "order.price"
        , order (fun _ (o : Order.request) -> snd (kind_code o.kind))
        )
      ]
  in
  let meta =
    Printf.sprintf
      {|{"ids":[%s]}|}
      (String.concat "," (List.map json_string (List.rev !table)))
  in
  write_columns out ~meta columns
;;
