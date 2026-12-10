open RheoTrading

(* Shared command-line parsing for strategies and configuration utilities.
   Explicit flags win; there is no environment-variable or .env fallback. *)

exception Error of string

(* days-from-civil (Howard Hinnant) and back, for strict YYYY-MM-DD parsing
   without a calendar dependency *)
let days_from_civil y m d =
  let y = if m <= 2 then y - 1 else y in
  let era = (if y >= 0 then y else y - 399) / 400 in
  let yoe = y - (era * 400) in
  let doy =
    (((153 * if m > 2 then m - 3 else m + 9) + 2) / 5) + d - 1
  in
  let doe = (yoe * 365) + (yoe / 4) - (yoe / 100) + doy in
  (era * 146097) + doe - 719468
;;

let is_leap y = (y mod 4 = 0 && y mod 100 <> 0) || y mod 400 = 0
let month_days = [| 31; 28; 31; 30; 31; 30; 31; 31; 30; 31; 30; 31 |]

let is_digits s =
  let rec loop i =
    i = String.length s
    || ((s.[i] >= '0' && s.[i] <= '9') && loop (i + 1))
  in
  String.length s > 0 && loop 0
;;

(* midnight IST of a YYYY-MM-DD date as unix seconds; bar timestamps use the
   same fixed +05:30 offset (see the data emitter) *)
let unix_of_date s =
  let bad () =
    raise (Error (Printf.sprintf "bad date %S (want YYYY-MM-DD)" s))
  in
  match String.split_on_char '-' s with
  | [ ys; ms; ds ]
    when String.length ys = 4
         && String.length ms = 2
         && String.length ds = 2
         && is_digits ys
         && is_digits ms
         && is_digits ds ->
    let y = int_of_string ys
    and m = int_of_string ms
    and d = int_of_string ds in
    let dim =
      if m < 1 || m > 12
      then 0
      else if m = 2 && is_leap y
      then 29
      else month_days.(m - 1)
    in
    if d < 1 || d > dim then bad ();
    Int64.(sub (mul (of_int (days_from_civil y m d)) 86400L) 19800L)
  | _ -> bad ()
;;

let usage =
  "strategy [--costs PRESET] [cost options] [--from YYYY-MM-DD] \
   [--till YYYY-MM-DD]\n\n\
   Presets: none | futures | japan_futures | synthetic_futures | \
   simple\n\
   (aliases: india=futures, synthetic/options=synthetic_futures)\n\n\
   --from/--till restrict the backtest to a date window (IST; --till \
   is inclusive).\n\n\
   Use --schema for the machine-readable defaults and --print-costs \
   to show the effective model."
;;

let parse_raw argv =
  let current = ref 0 in
  let preset_arg = ref None in
  let overrides = ref [] in
  (* knob values given on the command line, newest first *)
  let tick_size = ref None in
  let opt_tick_size = ref None in
  let lot_size = ref Config.default_lot_size in
  let initial_balance = ref Config.default_initial_balance in
  let from_arg = ref None in
  let till_arg = ref None in
  let print_costs = ref false in
  let instrument = ref Config.Plain in
  let output = ref Config.Csv in
  let back_adjust = ref true in
  let set_float r = Arg.Float (fun x -> r := Some x) in
  let specs =
    [ ( "--costs"
      , Arg.String (fun s -> preset_arg := Some s)
      , "PRESET  none | futures | japan_futures | synthetic_futures \
         | simple" )
    ]
    @ List.map
        (fun (k : Costs.knob) ->
           ( "--"
             ^ String.map (fun c -> if c = '_' then '-' else c) k.key
           , Arg.Float (fun x -> overrides := (k, x) :: !overrides)
           , "F  " ^ k.label ))
        Costs.knobs
    @ [ ( "--tick-size"
        , set_float tick_size
        , "F  futures tick override (default: NSE price step; Nikkei \
           mini 5)" )
      ; ( "--opt-tick-size"
        , set_float opt_tick_size
        , "F  option tick size (default 0.05)" )
      ; ( "--lot-size"
        , Arg.Float (fun x -> lot_size := x)
        , "F  contract lot size (default 65)" )
      ; ( "--initial-balance"
        , Arg.Float (fun x -> initial_balance := x)
        , "F  starting account balance (default 3000000)" )
      ; ( "--from"
        , Arg.String (fun s -> from_arg := Some s)
        , "YYYY-MM-DD  first day of the backtest (IST)" )
      ; ( "--till"
        , Arg.String (fun s -> till_arg := Some s)
        , "YYYY-MM-DD  last day of the backtest, inclusive (IST)" )
      ; ( "--instrument"
        , Arg.Symbol
            ( [ "plain"; "synthetic" ]
            , fun s ->
                instrument
                := if s = "synthetic" then Config.Synthetic else Plain
            )
        , "  input stream: plain OHLC bars (default) or synthetic \
           option events" )
      ; ( "--no-back-adjust"
        , Arg.Clear back_adjust
        , " keep signal history unadjusted at synthetic rolls" )
      ; ( "--binary"
        , Arg.Unit (fun () -> output := Config.Binary)
        , " write binary columns (docs/protocol/results.md) instead of \
           the CSV report" )
      ; ( "--print-costs"
        , Arg.Set print_costs
        , "print the effective cost model to stderr" )
      ]
  in
  let anon arg = raise (Error ("unexpected argument: " ^ arg)) in
  Arg.parse_argv ~current argv (Arg.align specs) anon usage;
  let p = Costs.default_params in
  let choose current fallback =
    Option.value current ~default:fallback
  in
  let preset =
    match !preset_arg with
    | None -> p.preset
    | Some s ->
      (match Costs.preset_of_string s with
       | Some preset -> preset
       | None ->
         raise
           (Error
              (Printf.sprintf
                 "unknown --costs preset %S (want \
                  none|futures|japan_futures|synthetic_futures|simple)"
                 s)))
  in
  let params : Costs.params =
    List.fold_left
      (fun params ((k : Costs.knob), x) -> k.set params x)
      { p with
        preset
      ; tick_size_override =
          (match !tick_size with
           | None -> p.tick_size_override
           | Some v -> Some v)
      ; opt_tick_size = choose !opt_tick_size p.opt_tick_size
      }
      (List.rev !overrides)
  in
  if !lot_size <= 0. || not (Float.is_finite !lot_size)
  then raise (Error "--lot-size must be a finite number > 0");
  if !initial_balance <= 0. || not (Float.is_finite !initial_balance)
  then raise (Error "--initial-balance must be a finite number > 0");
  let from_ts = Option.map unix_of_date !from_arg in
  let till_ts =
    (* exclusive bound: first midnight IST after the till date *)
    Option.map (fun s -> Int64.add (unix_of_date s) 86400L) !till_arg
  in
  (match from_ts, till_ts with
   | Some f, Some t when Int64.compare f t >= 0 ->
     raise (Error "--from must not be after --till")
   | _ -> ());
  let costs = Costs.of_params params in
  let explicit =
    !preset_arg <> None
    || !overrides <> []
    || !tick_size <> None
    || !opt_tick_size <> None
  in
  if !print_costs
  then
    Printf.eprintf
      "costs: %s [%s]\n%!"
      costs.desc
      (if explicit then "cli" else "default");
  ({ run =
       { lot_size = !lot_size
       ; initial_balance = !initial_balance
       ; costs
       ; back_adjust = !back_adjust
       }
   ; instrument = !instrument
   ; output = !output
   ; params
   ; from_ts
   ; till_ts
   }
   : Config.t)
;;

let wants_schema argv =
  Array.exists (fun a -> a = "--schema" || a = "--costs-schema") argv
;;

let parse argv =
  if wants_schema argv
  then (
    print_string (Costs_schema.json ());
    exit 0);
  try parse_raw argv with
  | Error msg ->
    prerr_endline ("costs: " ^ msg);
    exit 2
  | Invalid_argument msg ->
    prerr_endline msg;
    exit 2
  | Arg.Bad msg ->
    prerr_string msg;
    exit 2
  | Arg.Help msg ->
    print_string msg;
    exit 0
;;

(* Read the stream named by [config.instrument] from stdin and write the
   report named by [config.output]: CSV rows as bars close, or binary columns
   once the run ends. *)
let run (config : Config.t) strategy =
  let rolls = config.instrument = Synthetic in
  let lot_size = config.run.lot_size in
  let names = (Instance.create strategy).observation_names in
  let t0 = Sys.time () in
  let from_ts = config.from_ts
  and till_ts = config.till_ts in
  let events =
    match config.instrument with
    | Plain ->
      Seq.flat_map Event.of_bar (Feed.stdin_bars ~from_ts ~till_ts ())
    | Synthetic -> Feed.stdin_synthetic_events ~from_ts ~till_ts ()
  in
  (match config.output with
   | Csv ->
     print_endline (Csv_report.csv_header ~rolls names);
     Backtest.run ~config:config.run strategy events ~on_bar:(fun r ->
       print_endline (Csv_report.csv_row ~rolls ~lot_size r))
   | Binary ->
     let reports = ref [] in
     Backtest.run ~config:config.run strategy events ~on_bar:(fun r ->
       reports := r :: !reports);
     set_binary_mode_out stdout true;
     Binary_report.write
       stdout
       ~rolls
       ~lot_size
       names
       (Array.of_list (List.rev !reports)));
  prerr_endline "End of stream";
  Printf.eprintf "Execution time: %.4f seconds\n" (Sys.time () -. t0)
;;
