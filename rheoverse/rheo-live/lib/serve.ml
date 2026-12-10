(* [<strategy> serve] and [<strategy> shadow]: the lockstep loop. Read one
   input line, step, write exactly one reply line and flush, until stdin
   ends (exit 0). A broken protocol rule exits 2 and an exception in the
   strategy exits 1, with the reason on stderr (docs/protocol/strategy.md). *)

let lockstep ~decode ~step ~encode init =
  Printexc.record_backtrace true;
  let rec loop state =
    match In_channel.input_line stdin with
    | None -> ()
    | Some line ->
      let state, outputs = step state (decode line) in
      print_string (encode outputs);
      print_char '\n';
      flush stdout;
      loop state
  in
  match loop init with
  | () -> exit 0
  | exception Protocol.Violation reason ->
    prerr_endline ("strategy protocol: " ^ reason);
    exit 2
  | exception e ->
    prerr_endline ("strategy failed: " ^ Printexc.to_string e);
    Printexc.print_backtrace stderr;
    exit 1
;;

let serve strategy =
  lockstep
    ~decode:(Protocol.decode Protocol.input_of_yojson)
    ~step:Runtime.step
    ~encode:(Protocol.encode Protocol.yojson_of_output)
    (Runtime.create strategy)
;;

let shadow strategy =
  lockstep
    ~decode:(Protocol.decode Protocol.Shadow.input_of_yojson)
    ~step:Runtime.Shadow.step
    ~encode:(Protocol.encode Protocol.Shadow.yojson_of_output)
    (Runtime.Shadow.create strategy)
;;
