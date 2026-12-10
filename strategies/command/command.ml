(* Entry point of every strategy executable: [<strategy> backtest ...] runs
   the stdin-to-CSV backtest; [<strategy> serve] is the strategy process of a
   live run and [<strategy> shadow] its shadow backtest, both over stdin and
   stdout (docs/protocol/strategy.md). *)

let usage name =
  Printf.sprintf
    "usage: %s backtest [options]   (see %s backtest --help)\n\
    \       %s serve | %s shadow   (docs/protocol/strategy.md)"
    name
    name
    name
    name
;;

let run (strategy : RheoTrading.Strategy.t) =
  let name =
    Filename.remove_extension (Filename.basename Sys.argv.(0))
  in
  (* the subcommand stands in for argv.(0), so the parser sees its own args *)
  let rest () = Array.sub Sys.argv 1 (Array.length Sys.argv - 1) in
  match Array.to_list Sys.argv with
  | _ :: "backtest" :: _ ->
    RheoBacktest.Cli.run (RheoBacktest.Cli.parse (rest ())) strategy
  | [ _; "serve" ] -> RheoLive.Serve.serve strategy
  | [ _; "shadow" ] -> RheoLive.Serve.shadow strategy
  | _ ->
    prerr_endline (usage name);
    exit 2
;;
