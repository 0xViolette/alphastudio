# Orders are capped in points past the touch

Decided on 8 Dec 2026, before PROD, from the UAT sessions of 7 and 8 Dec (`.scratch/live-boundary/issues/14-uat-demo-session.md` and `15-nubra-order-findings.md`).

- **A limit is a cap, not the price paid.** In the 8 Dec probes every order filled at or better than the market price when sent, even with a cap 2.8% past it. So the cap is set wide, to almost never miss. A miss costs a timeout and a chase, while a wide cap costs nothing unless the price spikes.
  - The first policy sat two ticks past the touch and missed whenever a stop fired in a moving market. It then chased the price: 3.1 points mean slippage on 7 Dec, and a halt at 15:07.
- **The room is in points:** `Policy.room` past each leg's touch, twice that on a pair's net price.
  - A synthetic's net price moves with the index point for point, whatever the premium. On 7 Dec it moved against an order by more than 5 points within 2 s less than 1 time in 100.
  - A share of the premium (the 7 Dec stopgap) was dropped. Premium has nothing to do with how fast the net moves, and near expiry it shrinks the room to almost nothing.
  - Each next order of a basket doubles the room.
  - 9 Dec, after the UAT rehearsal: the room starts at 5 points with 2 reprices (5, 10, 20), not 2.5 with 3. The widest cap is unchanged, and the first order survives a 10-point move in the net price. On 9 Dec a first order at 2.5 missed on a fast move and its reprice cost about 8 points.
  - Sizing the room from recent volatility waits for PROD data.
- **One leg goes as a plain order.** Nubra enforces only a strategy order's net price and fills its legs one by one, so leg completion is real. A strategy order can't sell, and Nubra refuses a lone leg's negative net price, so a one-leg order (a leg completion) is a plain order with its own side.
- **A reversal stays two baskets for now.** A single order for the closing and opening legs works on UAT (0.85 s at one strike, 1.81 s across strikes). It needs order management and the ledger to change, for a gain of one PROD round trip, so it waits until after go-live.
- **Real money is its own command.** `live trade` sends orders to PROD. It asks for confirmation, and a fresh run needs `--capital`. The wizard only paper trades.
