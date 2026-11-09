(* One compiled strategy graph. Creating another from the same strategy gives
   a fresh graph with empty history, which is how back-adjusted rolls rebuild
   state. *)

type inputs = {
  bar : Bar.t;
  lot_size : float;
  direction : float;
  open_lots : float;
  entry_price : float; (* nan when flat *)
  avg_entry_price : float; (* nan when flat *)
  initial_balance : float;
  cash : float;
  realised_pnl : float;
}

type t = {
  step : inputs -> Order.request list;
  observations : unit -> (string * float option) list;
  observation_names : string list;
}

let create (strategy : Strategy.t) =
  let module D = Rheo.Dsl.Make () in
  let module Env = Env.Make (D) in
  let observations = ref [] in
  let orders = ref [] in
  let module S = struct
    include D
    include Env
    module Ta = RheoTa.Make (D) (Env)

    let observe s name = observations := (s, name) :: !observations

    let kind_signal = function
      | Order.Market -> pure Order.Market
      | Limit p -> lift (fun p -> Order.Limit p) p
      | Stop p -> lift (fun p -> Order.Stop p) p

    let new_order id action target kind when_ =
      let make = pure (fun target kind -> { Order.id; action = action target; kind }) in
      let request = make <*> target <*> kind_signal kind in
      orders := cond when_ request (undefined ()) :: !orders

    let enter_long id = new_order id (fun t -> Order.Enter_long t)
    let enter_short id = new_order id (fun t -> Order.Enter_short t)
    let exit_long id = new_order id (fun _ -> Order.Exit_long) (const 0.)
    let exit_short id = new_order id (fun _ -> Order.Exit_short) (const 0.)
  end in
  strategy (module S);
  let orders = List.rev !orders in
  let observations = List.rev !observations in
  let module M = (val D.compile ()) in
  let step (i : inputs) =
    M.step
      [
        Set (Env.open_, i.bar.open_);
        Set (Env.high, i.bar.high);
        Set (Env.low, i.bar.low);
        Set (Env.close, i.bar.close);
        Set (Env.lot_size, i.lot_size);
        Set (Env.Position.direction, i.direction);
        Set (Env.Position.open_lots, i.open_lots);
        Set (Env.Position.entry_price, i.entry_price);
        Set (Env.Position.avg_entry_price, i.avg_entry_price);
        Set (Env.Account.initial_balance, i.initial_balance);
        Set (Env.Account.cash, i.cash);
        Set (Env.Account.realised_pnl, i.realised_pnl);
      ];
    List.filter_map M.value orders
  in
  {
    step;
    observations =
      (fun () -> List.map (fun (s, name) -> (name, M.value s)) observations);
    observation_names = List.map snd observations;
  }

(* the same inputs seen from the next contract: every price level moves by
   the roll gap, account and size do not *)
let shift gap (i : inputs) =
  let b = i.bar in
  {
    i with
    bar =
      {
        b with
        open_ = b.open_ +. gap;
        high = b.high +. gap;
        low = b.low +. gap;
        close = b.close +. gap;
      };
    entry_price = i.entry_price +. gap;
    avg_entry_price = i.avg_entry_price +. gap;
  }

(* a fresh graph stepped through [history], newest first *)
let replay strategy history =
  let t = create strategy in
  List.iter (fun i -> ignore (t.step i)) (List.rev history);
  t
