type t = {
  timestamp : int64;
  open_ : float;
  high : float;
  low : float;
  close : float;
}

(* the same-strike option pair behind a synthetic price *)
type legs = { call : float; put : float; strike : float }

let synthetic legs = legs.strike +. legs.call -. legs.put
