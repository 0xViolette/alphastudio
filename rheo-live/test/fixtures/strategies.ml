(* strategies.exe NAME serve|shadow: a test strategy as a strategy process *)
let () =
  match Sys.argv with
  | [| _; name; mode |] when List.mem_assoc name Fixtures.all ->
    let strategy = List.assoc name Fixtures.all in
    (match mode with
     | "serve" -> RheoLive.Serve.serve strategy
     | "shadow" -> RheoLive.Serve.shadow strategy
     | _ ->
       prerr_endline "usage: strategies.exe NAME serve|shadow";
       exit 2)
  | _ ->
    prerr_endline
      ("usage: strategies.exe NAME serve|shadow, NAME one of: "
       ^ String.concat ", " (List.map fst Fixtures.all));
    exit 2
;;
