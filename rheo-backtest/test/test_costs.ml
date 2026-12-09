open RheoTrading
open RheoBacktest

let failures = ref 0
let tol = 1e-9

let check label got want =
  let ok =
    Float.abs (got -. want) <= tol *. Float.max 1. (Float.abs want)
  in
  if not ok then incr failures;
  Printf.printf
    "  %-34s got=%-18.10g want=%-18.10g %s\n"
    label
    got
    want
    (if ok then "OK" else "MISMATCH")
;;

let check_bool label got =
  if not got then incr failures;
  Printf.printf
    "  %-34s got=%-18s %s\n"
    label
    (string_of_bool got)
    (if got then "OK" else "MISMATCH")
;;

let check_str label got want =
  let ok = String.equal got want in
  if not ok then incr failures;
  Printf.printf
    "  %-34s got=%-18s want=%-18s %s\n"
    label
    got
    want
    (if ok then "OK" else "MISMATCH")
;;

let bar : Bar.t =
  { timestamp = 0L
  ; open_ = 20_000.
  ; high = 20_100.
  ; low = 19_900.
  ; close = 20_000.
  }
;;

let ctx ?(lots = 8.) ?(lot_size = 65.) kind side =
  { Costs.side
  ; kind
  ; price = 20_000.
  ; lots
  ; lot_size
  ; bar
  ; legs = None
  }
;;

let round_trip model ~lot_size ~lots ~price kind side =
  let fill =
    { Costs.side
    ; kind
    ; price
    ; lots
    ; lot_size
    ; bar =
        { bar with
          open_ = price
        ; high = price +. 100.
        ; low = price -. 100.
        ; close = price
        }
    ; legs = None
    }
  in
  model.Costs.apply fill
;;

let raises f =
  try
    f ();
    false
  with
  | Cli.Error _ | Invalid_argument _ -> true
;;

let () =
  print_endline "== cost models";
  let futures = Costs.of_params Costs.default_params in
  let buy =
    round_trip
      futures
      ~lot_size:65.
      ~lots:1.
      ~price:22_800.
      (Order.Limit 22_800.)
      Order.Buy
  in
  let sell =
    round_trip
      futures
      ~lot_size:65.
      ~lots:1.
      ~price:22_800.
      (Order.Limit 22_800.)
      Order.Sell
  in
  check "futures buy fee" buy.fee 86.991068;
  check "futures sell fee" sell.fee 798.351068;
  check "futures round-trip fee" (buy.fee +. sell.fee) 885.342136;
  check
    "futures slippage (mkt)"
    (round_trip
       futures
       ~lot_size:65.
       ~lots:1.
       ~price:22_800.
       Order.Market
       Order.Buy)
      .slippage
    2.10;
  check
    "futures limit slippage"
    (round_trip
       futures
       ~lot_size:65.
       ~lots:1.
       ~price:22_800.
       (Order.Limit 22_800.)
       Order.Buy)
      .slippage
    0.;
  let gap_bar : Bar.t =
    { timestamp = 0L
    ; open_ = 24_513.
    ; high = 24_530.
    ; low = 24_493.
    ; close = 24_513.
    }
  in
  let gap_ctx side =
    { Costs.side
    ; kind = Order.Market
    ; price = 24_513.
    ; lots = 1.
    ; lot_size = 65.
    ; bar = gap_bar
    ; legs = None
    }
  in
  let buy = futures.Costs.apply (gap_ctx Order.Buy) in
  let sell = futures.Costs.apply (gap_ctx Order.Sell) in
  check
    "buy slippage rounds up to tick"
    (24_513. +. buy.slippage)
    24_513.5;
  check
    "sell slippage rounds down to tick"
    (24_513. -. sell.slippage)
    24_512.5;
  let japan =
    Costs.of_params
      { Costs.default_params with preset = Costs.Japan_futures }
  in
  check
    "japan buy fee"
    (round_trip
       japan
       ~lot_size:100.
       ~lots:2.
       ~price:20_000.
       (Order.Limit 20_000.)
       Order.Buy)
      .fee
    80.;
  check
    "japan sell fee"
    (round_trip
       japan
       ~lot_size:100.
       ~lots:2.
       ~price:20_000.
       (Order.Limit 20_000.)
       Order.Sell)
      .fee
    80.;
  check
    "japan slippage (mkt)"
    (round_trip
       japan
       ~lot_size:100.
       ~lots:1.
       ~price:20_000.
       Order.Market
       Order.Buy)
      .slippage
    10.;
  let synthetic =
    Costs.of_params
      { Costs.default_params with preset = Costs.Synthetic_futures }
  in
  let syn_buy =
    round_trip
      synthetic
      ~lot_size:65.
      ~lots:8.
      ~price:20_000.
      (Order.Limit 20_000.)
      Order.Buy
  in
  let syn_sell =
    round_trip
      synthetic
      ~lot_size:65.
      ~lots:8.
      ~price:20_000.
      (Order.Limit 20_000.)
      Order.Sell
  in
  check "synthetic buy fee" syn_buy.fee 253.8252448;
  check "synthetic sell fee" syn_sell.fee 284.4012448;
  check
    "synthetic slippage (mkt)"
    (round_trip
       synthetic
       ~lot_size:65.
       ~lots:8.
       ~price:20_000.
       Order.Market
       Order.Buy)
      .slippage
    1.90;
  check
    "synthetic limit slippage"
    (round_trip
       synthetic
       ~lot_size:65.
       ~lots:8.
       ~price:20_000.
       (Order.Limit 20_000.)
       Order.Buy)
      .slippage
    0.;
  let none =
    Costs.of_params
      { Costs.default_params with preset = Costs.No_costs }
  in
  check
    "none fee"
    (round_trip
       none
       ~lot_size:65.
       ~lots:1.
       ~price:22_800.
       Order.Market
       Order.Buy)
      .fee
    0.;
  check
    "none slippage"
    (round_trip
       none
       ~lot_size:65.
       ~lots:1.
       ~price:22_800.
       Order.Market
       Order.Buy)
      .slippage
    0.;
  let simple =
    Costs.of_params
      { Costs.default_params with
        preset = Costs.Simple
      ; fee_per_contract = 40.
      ; tick_size_override = Some 5.
      }
  in
  check
    "simple flat plus per-contract fee"
    (round_trip
       simple
       ~lot_size:100.
       ~lots:3.
       ~price:20_000.
       (Order.Limit 20_000.)
       Order.Buy)
      .fee
    140.;
  print_endline "== tick sizes";
  check "tick below 15k" (Costs.tick_size_for_price 14_999.) 0.05;
  check "tick at 15k" (Costs.tick_size_for_price 15_000.) 0.10;
  check "tick below 30k" (Costs.tick_size_for_price 29_999.) 0.10;
  check "tick at 30k" (Costs.tick_size_for_price 30_000.) 0.20;
  check
    "tick override"
    (Costs.tick_size
       { Costs.default_params with tick_size_override = Some 0.25 }
       (ctx (Order.Limit 20_000.) Order.Buy))
    0.25;
  print_endline "== presets and validation";
  check_str
    "alias synthetic"
    (Costs.preset_name
       (Option.get (Costs.preset_of_string "synthetic")))
    "synthetic_futures";
  check_str
    "alias india"
    (Costs.preset_name (Option.get (Costs.preset_of_string "india")))
    "futures";
  check_bool
    "negative slip rejected"
    (raises (fun () ->
       ignore
         (Costs.of_params
            { Costs.default_params with slip_ticks = -1. })));
  check_bool
    "zero tick rejected"
    (raises (fun () ->
       ignore
         (Costs.of_params
            { Costs.default_params with opt_tick_size = 0. })));
  print_endline "== CLI";
  let cfg = Cli.parse_raw [| "strategy"; "--costs"; "none" |] in
  check_str "cli none" cfg.run.costs.name "none";
  let cfg =
    Cli.parse_raw
      [| "strategy"
       ; "--costs"
       ; "synthetic"
       ; "--call-premium-pct"
       ; "2.5"
       ; "--lot-size"
       ; "70"
      |]
  in
  check_str "cli synthetic" cfg.run.costs.name "synthetic_futures";
  check "cli call premium" cfg.params.call_premium_pct 2.5;
  check "cli lot size" cfg.run.lot_size 70.;
  let cfg =
    Cli.parse_raw [| "strategy"; "--fee-per-contract"; "40" |]
  in
  check "cli per-contract fee" cfg.params.fee_per_contract 40.;
  check_bool
    "cli invalid slip"
    (raises (fun () ->
       ignore (Cli.parse_raw [| "strategy"; "--slip-ticks"; "-1." |])));
  check_bool
    "cli unknown preset"
    (raises (fun () ->
       ignore (Cli.parse_raw [| "strategy"; "--costs"; "bogus" |])));
  let cfg =
    Cli.parse_raw
      [| "strategy"
       ; "--costs"
       ; "none"
       ; "--from"
       ; "2024-01-01"
       ; "--till"
       ; "2024-12-31"
      |]
  in
  check_bool "cli from" (cfg.from_ts = Some 1704047400L);
  check_bool "cli till is exclusive" (cfg.till_ts = Some 1735669800L);
  check_bool
    "cli leap day"
    (raises (fun () ->
       ignore (Cli.parse_raw [| "strategy"; "--from"; "2023-02-29" |])));
  check_bool
    "cli feb 30 rejected"
    (raises (fun () ->
       ignore (Cli.parse_raw [| "strategy"; "--from"; "2024-02-30" |])));
  check_bool
    "cli bad month"
    (raises (fun () ->
       ignore (Cli.parse_raw [| "strategy"; "--from"; "2024-13-01" |])));
  check_bool
    "cli bad format"
    (raises (fun () ->
       ignore (Cli.parse_raw [| "strategy"; "--from"; "01-01-2024" |])));
  check_bool
    "cli from after till"
    (raises (fun () ->
       ignore
         (Cli.parse_raw
            [| "strategy"
             ; "--from"
             ; "2025-01-01"
             ; "--till"
             ; "2024-01-01"
            |])));
  (* a fill from the former Python option model's trade log: SE, 5 lots,
     sell call 298.15 / buy put 258.70 at strike 17850 *)
  let legs : Bar.legs =
    { call = 298.15; put = 258.70; strike = 17_850. }
  in
  let with_legs =
    synthetic.Costs.apply
      { Costs.side = Order.Sell
      ; kind = Order.Stop 17_889.45
      ; price = Bar.synthetic legs
      ; lots = 5.
      ; lot_size = 65.
      ; bar = gap_bar
      ; legs = Some legs
      }
  in
  check "option legs fee" with_legs.fee 270.39404974538746;
  check "option legs slippage" with_legs.slippage (1.54075 +. 1.3435);
  check
    "option legs limit has no slippage"
    (synthetic.Costs.apply
       { Costs.side = Order.Buy
       ; kind = Order.Limit 17_889.45
       ; price = Bar.synthetic legs
       ; lots = 5.
       ; lot_size = 65.
       ; bar = gap_bar
       ; legs = Some legs
       })
      .slippage
    0.;
  let schema = Costs_schema.json () in
  let contains needle =
    let n = String.length needle in
    let rec loop i =
      i + n <= String.length schema
      && (String.sub schema i n = needle || loop (i + 1))
    in
    loop 0
  in
  check_bool "schema as_of" (contains "\"as_of\":\"2026-10-22\"");
  check_bool "schema defaults" (contains "\"slip_ticks\":1");
  check_bool "schema knobs" (contains "\"call_premium_pct\"");
  print_newline ();
  if !failures = 0
  then print_endline "All cost checks passed."
  else (
    Printf.eprintf "%d cost mismatch(es) found.\n" !failures;
    exit 1)
;;
