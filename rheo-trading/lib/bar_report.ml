(* Everything that happened on one bar. *)
type t = {
  bar : Bar.t;
  fills : Order.fill list;
  orders : Order.request list; (* the working set after this bar's step *)
  new_orders : Order.request list;
  observations : (string * float option) list;
  roll_gap : float option; (* synthetic only: the roll that happened in this bar *)
}
