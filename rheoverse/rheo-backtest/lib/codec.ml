open RheoTrading

(* OHLC protocol
   - Encoding: binary
   - Byte order: little-endian
   - Message size: 40 bytes
   - Floating-point representation: IEEE 754 binary64 (`float64`)

   +--------+------+---------+-----------+
   | Offset | Size | Type    | Field     |
   +--------+------+---------+-----------+
   | 0      | 8    | uint64  | timestamp |
   | 8      | 8    | float64 | open      |
   | 16     | 8    | float64 | high      |
   | 24     | 8    | float64 | low       |
   | 32     | 8    | float64 | close     |
   +--------+------+---------+-----------+
*)
module Ohlc = struct
  let message_size = 40

  let decode bytes : Bar.t =
    let bytes_to_float offset =
      Int64.float_of_bits (Bytes.get_int64_le bytes offset)
    in
    { timestamp = Bytes.get_int64_le bytes 0
    ; open_ = bytes_to_float 8
    ; high = bytes_to_float 16
    ; low = bytes_to_float 24
    ; close = bytes_to_float 32
    }
  ;;
end

(* Synthetic event protocol (docs/protocol/synthetic.md): a tag byte, then a
   little-endian payload whose size the tag fixes.
   1 segment: uint64 timestamp, float64 open high low close call put strike
   2 roll:    uint64 timestamp, float64 exit call put strike, entry call put strike
   3 close:   uint64 timestamp
   4 split segment: uint64 timestamp, float64 path open high low close,
                    signal open high low close, call put strike *)
module Synthetic = struct
  let payload_size = function
    | 1 -> Some 64
    | 2 -> Some 56
    | 3 -> Some 8
    | 4 -> Some 96
    | _ -> None
  ;;

  let decode tag bytes : Event.t =
    let f i =
      Int64.float_of_bits (Bytes.get_int64_le bytes (8 + (8 * i)))
    in
    let timestamp = Bytes.get_int64_le bytes 0 in
    let legs i : Bar.legs =
      { call = f i; put = f (i + 1); strike = f (i + 2) }
    in
    let ohlc i : Bar.t =
      { timestamp
      ; open_ = f i
      ; high = f (i + 1)
      ; low = f (i + 2)
      ; close = f (i + 3)
      }
    in
    match tag with
    | 1 -> Event.segment ~legs:(legs 4) (ohlc 0)
    | 4 ->
      Segment { path = ohlc 0; signal = ohlc 4; legs = Some (legs 8) }
    | 2 -> Roll { timestamp; exit = legs 0; entry = legs 3 }
    | 3 -> Close timestamp
    | _ -> invalid_arg "Codec.Synthetic.decode: unknown tag"
  ;;
end
