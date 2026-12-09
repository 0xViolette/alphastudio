(* Not a trading strategy: a demo for checking the live order path on Nubra UAT.
   Every bar installs a buy stop [gap] points above the close and a sell stop
   [gap] below, one lot each. Flat, the first one crossed enters; after that,
   the opposite one reverses (a buy is skipped while long, a sell while short).
   A 30-minute bar mostly moves more than [gap], so it trades most bars,
   through the same stop triggers as the real strategies. *)
let strategy (module S : RheoTrading.Strategy.S) =
  let open S in
  let open S.Ops in
  let gap = !10. in
  let always = !1. > !0. in
  enter_long "long" !1. (Stop (close + gap)) always;
  enter_short "short" !1. (Stop (close - gap)) always;
  observe (close + gap) "buy stop";
  observe (close - gap) "sell stop"

let () = Command.run strategy
