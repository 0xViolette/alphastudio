(* Transaction costs and slippage for NSE equity derivatives.

   A model [t] maps each fill's context to a [result]: [slippage] is an
   adverse price adjustment in price units (buys fill higher, sells lower;
   the broker adds dir * slippage to the raw fill price) and [fee] is a
   cash amount debited from the account. Market/stop execution prices are
   rounded adversely to the instrument tick after slippage. Fill *detection*
   never depends on costs — only the executed price and the fee do.

   Rates are the NSE equity-derivatives schedule as of 2026-10-22:
     - NSE futures transaction charge  0.00183% each side (IPFT included)
     - NSE options transaction charge  0.03553% of premium each side
     - SEBI turnover fee               0.0001% each side
     - STT futures                     0.05% sell side
     - STT options                     0.15% of premium sell side
     - stamp duty futures              0.002% buy side
     - stamp duty options              0.003% of premium buy side
     - GST                             18% on brokerage + exchange + SEBI

   [Japan_futures] uses IBKR Japan's fixed Nikkei 225 mini rate of JPY 40 per
   contract per side, including exchange, clearing and 10% consumption tax.

   [Synthetic_futures] is the cost model of a two-leg synthetic future: buy
   call + sell put for a long, sell call + buy put for a short. Given the
   fill's option legs it prices slippage and fees from their real premiums;
   without legs it falls back to premiums as a fixed % of the price. Expiry is
   handled by rolling (see [Bar_execution.roll]), never by exercise. *)

type fill_ctx =
  { side : Order.side
  ; kind : float Order.kind
  ; price : float (* raw fill price, before slippage *)
  ; lots : float
  ; lot_size : float
  ; bar : Bar.t
  ; legs : Bar.legs option
    (* the option pair, when trading a synthetic *)
  }

type result =
  { slippage : float
  ; fee : float
  }

type preset =
  | No_costs
  | Futures
  | Japan_futures
  | Synthetic_futures
  | Simple

type params =
  { preset : preset
  ; slip_ticks : float
  ; slip_range_pct : float
  ; fee_per_order : float
  ; fee_per_contract : float
  ; japan_fee_per_contract : float
  ; call_premium_pct : float
  ; put_premium_pct : float
  ; opt_slip_ticks : float
  ; opt_slip_pct : float
  ; tick_size_override : float option
  ; opt_tick_size : float
  }

type t =
  { name : string
  ; desc : string
  ; apply : fill_ctx -> result
  }

let as_of = "2026-10-22"
let japan_as_of = "2026-12-01"

(* Annual/statutory rates, in basis points of the relevant turnover. *)
type rates =
  { nse_futures_txn_bps : float
  ; nse_options_txn_bps : float
  ; sebi_bps : float
  ; stt_futures_bps : float
  ; stt_options_bps : float
  ; stamp_futures_bps : float
  ; stamp_options_bps : float
  ; gst : float
  }

let rates =
  { nse_futures_txn_bps = 0.183
  ; nse_options_txn_bps = 3.553
  ; sebi_bps = 0.01
  ; stt_futures_bps = 5.
  ; stt_options_bps = 15.
  ; stamp_futures_bps = 0.2
  ; stamp_options_bps = 0.3
  ; gst = 0.18
  }
;;

let default_params =
  { preset = Futures
  ; slip_ticks = 1.
  ; slip_range_pct = 1.
  ; fee_per_order = 20.
  ; fee_per_contract = 0.
  ; japan_fee_per_contract = 40.
  ; call_premium_pct = 1.0
  ; put_premium_pct = 0.8
  ; opt_slip_ticks = 1.
  ; opt_slip_pct = 0.5
  ; tick_size_override = None
  ; opt_tick_size = 0.05
  }
;;

(* A cost setting that is a non-negative number. One row here gives it its
   default, validation, command-line flag and schema entry. *)
type knob =
  { key : string
  ; label : string
  ; unit : string
  ; default : float
  ; min : float
  ; applies_to : string list
  ; get : params -> float
  ; set : params -> float -> params
  }

let knob ?(unit = "") ?(min = 0.) key label applies_to get set =
  { key
  ; label
  ; unit
  ; default = get default_params
  ; min
  ; applies_to
  ; get
  ; set
  }
;;

let knobs =
  [ knob
      "slip_ticks"
      "Slippage ticks"
      [ "futures"; "japan_futures"; "simple" ]
      (fun p -> p.slip_ticks)
      (fun p v -> { p with slip_ticks = v })
  ; knob
      "slip_range_pct"
      "Slippage % of bar range"
      [ "futures"; "japan_futures" ]
      (fun p -> p.slip_range_pct)
      (fun p v -> { p with slip_range_pct = v })
  ; knob
      "fee_per_order"
      "Flat fee per order"
      [ "futures"; "synthetic_futures"; "simple" ]
      (fun p -> p.fee_per_order)
      (fun p v -> { p with fee_per_order = v })
  ; knob
      "fee_per_contract"
      "Fee per contract"
      [ "simple" ]
      (fun p -> p.fee_per_contract)
      (fun p v -> { p with fee_per_contract = v })
  ; knob
      "japan_fee_per_contract"
      "IBKR fixed fee per contract"
      ~unit:"JPY"
      [ "japan_futures" ]
      (fun p -> p.japan_fee_per_contract)
      (fun p v -> { p with japan_fee_per_contract = v })
  ; knob
      "call_premium_pct"
      "Call premium % of underlying"
      [ "synthetic_futures" ]
      (fun p -> p.call_premium_pct)
      (fun p v -> { p with call_premium_pct = v })
  ; knob
      "put_premium_pct"
      "Put premium % of underlying"
      [ "synthetic_futures" ]
      (fun p -> p.put_premium_pct)
      (fun p v -> { p with put_premium_pct = v })
  ; knob
      "opt_slip_ticks"
      "Option slippage ticks per leg"
      [ "synthetic_futures" ]
      (fun p -> p.opt_slip_ticks)
      (fun p v -> { p with opt_slip_ticks = v })
  ; knob
      "opt_slip_pct"
      "Option slippage % of premium"
      [ "synthetic_futures" ]
      (fun p -> p.opt_slip_pct)
      (fun p v -> { p with opt_slip_pct = v })
  ]
;;

let preset_name = function
  | No_costs -> "none"
  | Futures -> "futures"
  | Japan_futures -> "japan_futures"
  | Synthetic_futures -> "synthetic_futures"
  | Simple -> "simple"
;;

let preset_of_string s =
  match String.lowercase_ascii (String.trim s) with
  | "none" | "off" | "zero" -> Some No_costs
  | "futures" | "india" | "india_futures" -> Some Futures
  | "japan_futures" -> Some Japan_futures
  | "synthetic" | "synthetic_futures" | "synth" | "options" ->
    Some Synthetic_futures
  | "simple" -> Some Simple
  | _ -> None
;;

let presets =
  [ No_costs, "no costs, no slippage"
  ; ( Futures
    , "NSE index futures: NSE txn, SEBI, STT sell, stamp buy, GST" )
  ; ( Japan_futures
    , "Nikkei 225 mini: IBKR Japan fixed JPY 40/contract/side incl. \
       fees and consumption tax" )
  ; ( Synthetic_futures
    , "synthetic futures via two option legs: 2x brokerage/txn/SEBI, \
       STT on the sell leg, stamp on the buy leg" )
  ; Simple, "per-order and per-contract fees plus slippage only"
  ]
;;

let validate p =
  List.iter
    (fun k ->
       let v = k.get p in
       if (not (Float.is_finite v)) || v < k.min
       then
         invalid_arg
           (Printf.sprintf
              "costs: %s must be a finite number >= %g (got %g)"
              k.key
              k.min
              v))
    knobs;
  (match p.tick_size_override with
   | None -> ()
   | Some v ->
     if (not (Float.is_finite v)) || v <= 0.
     then
       invalid_arg
         (Printf.sprintf
            "costs: tick_size must be a finite number > 0 (got %g)"
            v));
  if (not (Float.is_finite p.opt_tick_size)) || p.opt_tick_size <= 0.
  then
    invalid_arg
      (Printf.sprintf
         "costs: opt_tick_size must be a finite number > 0 (got %g)"
         p.opt_tick_size)
;;

let none =
  { name = "none"
  ; desc = "no costs, no slippage"
  ; apply = (fun _ -> { slippage = 0.; fee = 0. })
  }
;;

(* NSE price steps: 0.05 below 15,000; 0.10 from 15,000 to 30,000; 0.20 above. *)
let tick_size_for_price price =
  if price < 15_000.
  then 0.05
  else if price < 30_000.
  then 0.10
  else 0.20
;;

let tick_size p ctx =
  Option.value
    p.tick_size_override
    ~default:(tick_size_for_price ctx.price)
;;

(* the parts' total, slippage or fees alike *)
let sum parts ctx =
  List.fold_left (fun acc f -> acc +. f ctx) 0. parts
;;

(* ---- slippage parts: fill_ctx -> price units ---- *)

let slip_ticks n ~tick_size_ _ = n *. tick_size_

let slip_range_frac f ctx =
  let b = ctx.bar in
  f *. (b.Bar.high -. b.Bar.low)
;;

(* ---- fee parts: fill_ctx -> currency ---- *)

let turnover ctx = ctx.price *. ctx.lots *. ctx.lot_size
let fee_per_order amt _ = amt
let fee_per_contract amt ctx = amt *. ctx.lots
let fee_bps turnover_bps turnover = turnover_bps *. 1e-4 *. turnover
let fee_bps_on_turnover bps ctx = fee_bps bps (turnover ctx)

(* GST-style tax on a sub-sum of other fee parts *)
let tax_on rate parts ctx = rate *. sum parts ctx

(* ---- composition ---- *)

let make ~name ~desc ~tick_size ~slip ~fee () =
  let open Order in
  { name
  ; desc
  ; apply =
      (fun ctx ->
        let dir = Float.of_int (sign_of_side ctx.side) in
        let exec_price, slippage =
          match ctx.kind with
          | Limit _ -> ctx.price, 0.
          | Market | Stop _ ->
            let unrounded =
              ctx.price +. (dir *. Float.max 0. (slip ctx))
            in
            let tick = tick_size ctx in
            let ticks = unrounded /. tick in
            (* a price already on the tick divides to within float error of
               a whole number: that number, not one tick further *)
            let nearest = Float.round ticks in
            let rounded =
              if Float.abs (ticks -. nearest) < 1e-9
              then nearest
              else (
                match ctx.side with
                | Buy -> Float.ceil ticks
                | Sell -> Float.floor ticks)
            in
            let exec_price = rounded *. tick in
            exec_price, dir *. (exec_price -. ctx.price)
        in
        (* turnover-based fees are charged on the final executed price *)
        { slippage
        ; fee = Float.max 0. (fee { ctx with price = exec_price })
        })
  }
;;

let futures p =
  let brokerage = fee_per_order p.fee_per_order in
  let txn = fee_bps_on_turnover rates.nse_futures_txn_bps in
  let sebi = fee_bps_on_turnover rates.sebi_bps in
  let stt ctx =
    match ctx.side with
    | Order.Buy -> 0.
    | Order.Sell -> fee_bps rates.stt_futures_bps (turnover ctx)
  in
  let stamp ctx =
    match ctx.side with
    | Order.Buy -> fee_bps rates.stamp_futures_bps (turnover ctx)
    | Order.Sell -> 0.
  in
  let gst = tax_on rates.gst [ brokerage; txn; sebi ] in
  make
    ~name:"futures"
    ~desc:
      (Printf.sprintf
         "futures (NSE, rates as of %s): slip %.2g tick + %g%% bar \
          range (mkt/stop); fee flat %g + txn %gbps + sebi %gbps + \
          stt %gbps(sell) + stamp %gbps(buy) + %g%% GST on \
          (flat+txn+sebi)"
         as_of
         p.slip_ticks
         p.slip_range_pct
         p.fee_per_order
         rates.nse_futures_txn_bps
         rates.sebi_bps
         rates.stt_futures_bps
         rates.stamp_futures_bps
         (rates.gst *. 100.))
    ~tick_size:(tick_size p)
    ~slip:(fun ctx ->
      sum
        [ slip_ticks p.slip_ticks ~tick_size_:(tick_size p ctx)
        ; slip_range_frac (p.slip_range_pct /. 100.)
        ]
        ctx)
    ~fee:(sum [ brokerage; txn; sebi; stt; stamp; gst ])
    ()
;;

let japan_futures p =
  let tick = Option.value p.tick_size_override ~default:5. in
  make
    ~name:"japan_futures"
    ~desc:
      (Printf.sprintf
         "japan_futures (Nikkei 225 mini, IBKR Japan fixed, checked \
          %s): slip %.2g tick + %g%% bar range (mkt/stop); fee %g \
          JPY/contract/side incl. exchange, clearing and consumption \
          tax"
         japan_as_of
         p.slip_ticks
         p.slip_range_pct
         p.japan_fee_per_contract)
    ~tick_size:(fun _ -> tick)
    ~slip:(fun ctx ->
      sum
        [ slip_ticks p.slip_ticks ~tick_size_:tick
        ; slip_range_frac (p.slip_range_pct /. 100.)
        ]
        ctx)
    ~fee:(fee_per_contract p.japan_fee_per_contract)
    ()
;;

let simple p =
  make
    ~name:"simple"
    ~desc:
      (Printf.sprintf
         "simple: slip %.2g tick (mkt/stop); fee flat %g + \
          %g/contract"
         p.slip_ticks
         p.fee_per_order
         p.fee_per_contract)
    ~tick_size:(tick_size p)
    ~slip:(fun ctx ->
      slip_ticks p.slip_ticks ~tick_size_:(tick_size p ctx) ctx)
    ~fee:
      (sum
         [ fee_per_order p.fee_per_order
         ; fee_per_contract p.fee_per_contract
         ])
    ()
;;

let approximate_synthetic p =
  let call_premium ctx = p.call_premium_pct /. 100. *. ctx.price in
  let put_premium ctx = p.put_premium_pct /. 100. *. ctx.price in
  let buy_premium ctx =
    match ctx.side with
    | Order.Buy -> call_premium ctx
    | Order.Sell -> put_premium ctx
  in
  let sell_premium ctx =
    match ctx.side with
    | Order.Buy -> put_premium ctx
    | Order.Sell -> call_premium ctx
  in
  let buy_turnover ctx =
    buy_premium ctx *. ctx.lots *. ctx.lot_size
  in
  let sell_turnover ctx =
    sell_premium ctx *. ctx.lots *. ctx.lot_size
  in
  let total_turnover ctx = buy_turnover ctx +. sell_turnover ctx in
  let brokerage _ = 2. *. p.fee_per_order in
  let txn ctx =
    fee_bps rates.nse_options_txn_bps (total_turnover ctx)
  in
  let sebi ctx = fee_bps rates.sebi_bps (total_turnover ctx) in
  let stt ctx = fee_bps rates.stt_options_bps (sell_turnover ctx) in
  let stamp ctx =
    fee_bps rates.stamp_options_bps (buy_turnover ctx)
  in
  let gst = tax_on rates.gst [ brokerage; txn; sebi ] in
  let leg_slip premium ctx =
    (p.opt_slip_ticks *. p.opt_tick_size)
    +. (p.opt_slip_pct /. 100. *. premium ctx)
  in
  make
    ~name:"synthetic_futures"
    ~desc:
      (Printf.sprintf
         "synthetic futures (options, rates as of %s): call premium \
          %g%%, put premium %g%%; slip per leg %.2g x %.2g tick + \
          %g%% premium (mkt/stop); fee 2 x flat %g + txn %gbps + \
          sebi %gbps on both legs + stt %gbps(sell leg) + stamp \
          %gbps(buy leg) + %g%% GST on (brokerage+txn+sebi)"
         as_of
         p.call_premium_pct
         p.put_premium_pct
         p.opt_slip_ticks
         p.opt_tick_size
         p.opt_slip_pct
         p.fee_per_order
         rates.nse_options_txn_bps
         rates.sebi_bps
         rates.stt_options_bps
         rates.stamp_options_bps
         (rates.gst *. 100.))
    ~tick_size:(tick_size p)
    ~slip:(fun ctx ->
      leg_slip call_premium ctx +. leg_slip put_premium ctx)
    ~fee:(sum [ brokerage; txn; sebi; stt; stamp; gst ])
    ()
;;

(* one option leg executed at [price], per the NSE options schedule *)
let option_leg_fee p ~side ~price ~lots ~lot_size =
  let turnover = price *. lots *. lot_size in
  let brokerage = p.fee_per_order in
  let txn = fee_bps rates.nse_options_txn_bps turnover in
  let sebi = fee_bps rates.sebi_bps turnover in
  let stt =
    match side with
    | Order.Sell -> fee_bps rates.stt_options_bps turnover
    | Buy -> 0.
  in
  let stamp =
    match side with
    | Order.Buy -> fee_bps rates.stamp_options_bps turnover
    | Sell -> 0.
  in
  brokerage
  +. txn
  +. sebi
  +. stt
  +. stamp
  +. (rates.gst *. (brokerage +. txn +. sebi))
;;

(* Both legs slip against the order, by ticks plus a % of their own premium,
   never below one tick; the synthetic moves by the legs' combined slippage. *)
let synthetic_with_legs p (ctx : fill_ctx) (legs : Bar.legs) =
  let open Order in
  let slips =
    match ctx.kind with
    | Limit _ -> false
    | Market | Stop _ -> true
  in
  let execute side premium =
    if not slips
    then premium
    else (
      let slip =
        (p.opt_slip_ticks *. p.opt_tick_size)
        +. (p.opt_slip_pct /. 100. *. premium)
      in
      Float.max
        p.opt_tick_size
        (premium +. (Float.of_int (sign_of_side side) *. slip)))
  in
  let call_side = ctx.side in
  let put_side =
    match call_side with
    | Buy -> Sell
    | Sell -> Buy
  in
  let call = execute call_side legs.call
  and put = execute put_side legs.put in
  let adverse side executed raw =
    Float.of_int (sign_of_side side) *. (executed -. raw)
  in
  let leg_fee side price =
    option_leg_fee
      p
      ~side
      ~price
      ~lots:ctx.lots
      ~lot_size:ctx.lot_size
  in
  { slippage =
      adverse call_side call legs.call
      +. adverse put_side put legs.put
  ; fee = leg_fee call_side call +. leg_fee put_side put
  }
;;

let synthetic p =
  let approximate = approximate_synthetic p in
  { approximate with
    apply =
      (fun ctx ->
        match ctx.legs with
        | Some legs -> synthetic_with_legs p ctx legs
        | None -> approximate.apply ctx)
  }
;;

let of_params p =
  validate p;
  match p.preset with
  | No_costs -> none
  | Futures -> futures p
  | Japan_futures -> japan_futures p
  | Synthetic_futures -> synthetic p
  | Simple -> simple p
;;
