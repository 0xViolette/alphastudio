open RheoTrading

(* Read the stream named by [config.instrument] from stdin and write the
   report named by [config.output]: CSV rows as bars close, or binary columns
   once the run ends. *)
let run_cli (config : Config.t) strategy =
  let rolls = config.instrument = Synthetic in
  let lot_size = config.run.lot_size in
  let names = (Instance.create strategy).observation_names in
  let t0 = Sys.time () in
  let from_ts = config.from_ts and till_ts = config.till_ts in
  let events =
    match config.instrument with
    | Plain -> Seq.flat_map Event.of_bar (Feed.stdin_bars ~from_ts ~till_ts ())
    | Synthetic -> Feed.stdin_synthetic_events ~from_ts ~till_ts ()
  in
  (match config.output with
  | Csv ->
      print_endline (Csv_report.csv_header ~rolls names);
      Runner.run ~config:config.run strategy events ~on_bar:(fun r ->
          print_endline (Csv_report.csv_row ~rolls ~lot_size r))
  | Binary ->
      let reports = ref [] in
      Runner.run ~config:config.run strategy events ~on_bar:(fun r -> reports := r :: !reports);
      set_binary_mode_out stdout true;
      Binary_report.write stdout ~rolls ~lot_size names (Array.of_list (List.rev !reports)));
  prerr_endline "End of stream";
  Printf.eprintf "Execution time: %.4f seconds\n" (Sys.time () -. t0)
