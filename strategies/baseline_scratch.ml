let strategy (module S : RheoTrading.Strategy.S) =
  let open S in
  let open S.Ops in
  let echannel = 10 in
  let schannel = 25 in
  let risk = 0.0030 in
  let leverage = 3.0 in
  let atr_mul = 2. in
  let ma = 65 in
  let atrbars = 20 in
  let atr = Ta.atr atrbars in
  (* let buffer = !0.1 * atr in *)
  let buffer = !0.05 in
  let le = Ta.highest echannel high + buffer in
  let se = Ta.lowest echannel low - buffer in
  let mov = Ta.ema ma close in
  let netequity =
    (Account.initial_balance + Account.realised_pnl) * !leverage
  in
  let qty1 = netequity * !risk / (!atr_mul * atr * lot_size) in
  let con1 = floor qty1 in
  let qty2 = netequity / (le * lot_size) in
  let con2 = floor qty2 in
  let qty3 = netequity / (se * lot_size) in
  let con3 = floor qty3 in
  let con4 = !2.0 in
  let finalcon = min con1 (min con2 con3) in
  let tradecon = max finalcon con4 in
  let lx = Ta.highest schannel high - (!atr_mul * atr) in
  let sx = Ta.lowest schannel low + (!atr_mul * atr) in
  let bullish = close > mov
  and bearish = close < mov in
  exit_long "2NL" (Stop lx) Position.is_long;
  exit_short "2NS" (Stop sx) Position.is_short;
  exit_short "LE cover" (Stop le) bullish;
  enter_long "LE" tradecon (Stop le) bullish;
  exit_long "SE cover" (Stop se) bearish;
  enter_short "SE" tradecon (Stop se) bearish;
  observe atr "atr";
  observe mov "mov";
  observe tradecon "tradecon";
  observe lx "lx2n";
  observe sx "sx2n"
;;

let () = Command.run strategy
