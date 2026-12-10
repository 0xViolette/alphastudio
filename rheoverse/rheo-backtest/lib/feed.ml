open RheoTrading
module C = Codec.Ohlc

(* Inputs are chronological, so the window is skip + stop: anything before
   [from_ts] is skipped and the stream ends at [till_ts] (exclusive). *)
let windowed ~from_ts ~till_ts timestamp next =
  let rec go () =
    match next () with
    | None -> Seq.Nil
    | Some item ->
      let ts = timestamp item in
      let before_from =
        match from_ts with
        | Some f -> Int64.compare ts f < 0
        | None -> false
      in
      let past_till =
        match till_ts with
        | Some t -> Int64.compare ts t >= 0
        | None -> false
      in
      if past_till
      then Seq.Nil
      else if before_from
      then go ()
      else Seq.Cons (item, go)
  in
  go
;;

let read ic buf =
  match Stdin.read_exactly ic buf with
  | `Ok -> true
  | `Eof -> false
  | `Truncated (received, expected) ->
    Stdin.die
      "truncated record: received %d bytes, expected %d"
      received
      expected
;;

let stdin_bars ?(from_ts = None) ?(till_ts = None) () : Bar.t Seq.t =
  Stdin.refuse_tty ();
  let buf = Bytes.create C.message_size in
  let next () =
    if read In_channel.stdin buf then Some (C.decode buf) else None
  in
  windowed ~from_ts ~till_ts (fun (b : Bar.t) -> b.timestamp) next
;;

let stdin_synthetic_events ?(from_ts = None) ?(till_ts = None) ()
  : Event.t Seq.t
  =
  Stdin.refuse_tty ();
  let tag = Bytes.create 1 in
  let next () =
    if not (read In_channel.stdin tag)
    then None
    else (
      let t = Bytes.get_uint8 tag 0 in
      match Codec.Synthetic.payload_size t with
      | None -> Stdin.die "unknown synthetic record tag %d" t
      | Some size ->
        let payload = Bytes.create size in
        if not (read In_channel.stdin payload)
        then
          Stdin.die "truncated record: missing payload for tag %d" t;
        Some (Codec.Synthetic.decode t payload))
  in
  windowed ~from_ts ~till_ts Event.timestamp next
;;
