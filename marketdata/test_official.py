"""The exchanges' daily files, in each of their layouts, become the same table in the same units."""

import io
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

from marketdata import official
from marketdata.contracts import Contract, symbol
from marketdata.fetch import Failed

UDIFF = ("TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,"
         "FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,"
         "TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4\n")
NSE_FO = UDIFF + (
    "2024-01-02,2024-01-02,FO,NSE,STO,114864,,ESCORTS,,2024-01-25,2024-01-25,3150.00,CE,ESCORTS24JAN3150CE,50.15,50.15,26.45,"
    "29.85,28.85,50.65,2887.65,29.85,31075,3850,197,172507458.75,147,F1,275,,,,,\n"
    "2024-01-02,2024-01-02,FO,NSE,STO,95672,,ESCORTS,,2024-02-29,2024-02-29,3150.00,PE,ESCORTS24FEB3150PE,0.00,0.00,0.00,"
    "194.30,0.00,194.30,2887.65,282.30,0,0,0,0.00,0,F1,275,,,,,\n"
    "2024-01-02,2024-01-02,FO,NSE,IDF,1,,NIFTY,,2024-01-25,2024-01-25,,,NIFTY24JANFUT,21800.00,21850.00,21700.00,21750.00,"
    "21751.00,21800.00,21665.80,21750.00,12500000,50,1000,1089000000.00,900,F1,50,,,,,\n")
BSE_FO = UDIFF + (
    "2026-12-23,2026-12-23,FO,BSE,IDO,826539,,SENSEX,,2026-12-24,2026-12-24,85000.00,PE,SENSEX26D2485000PE,100.00,140.00,60.00,"
    "80.00,81.00,90.00,84990.00,80.00,4000,20,2000,170200000.00,50,F1,20,,,,,\n")
NSE_OLD = ("INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,OPEN_INT,"
           "CHG_IN_OI,TIMESTAMP,\n"
           "FUTSTK,SBIN,25-Oct-2018,0,XX,260,268,258,266,266,1000,7920,51000000,3000,10-OCT-2018,\n"
           "OPTSTK,SBIN,25-Oct-2018,260,CE,8,12,6,10,10,200,1614,9000,3000,10-OCT-2018,\n"
           "OPTSTK,SBIN,25-Oct-2018,262.5,PE,0,0,0,9,9,0,0,6000,0,10-OCT-2018,\n")
BSE_OLD = ("Contract Type,Symbol,Expiry,Strike,Option Type,Open,High,Low,Close,L T Date,Wt. Avg. Price,Prem/Disc,Prem/Disc(%),"
           "Contracts Traded,Turnover(Rs Lakhs),Open Interest,Change in OI,% Change in OI,Cost of Carry % p.a.,Margin %,"
           "Margin Value,Is Traded\n"
           "IO,SENSEX2381165300PE,11 Aug 2023,65300.00,PUT,30.00,98.85,0.05,65322.65,11 Aug 2023,65321.2715,  -,  -,8659447,"
           "56564608.84,0,-38860,-100.00,  -,  -,  -,Y\n"
           "IO,SENSEX2381865300CE,18 Aug 2023,65300.00,CALL,300.00,400.00,200.00,350.00,11 Aug 2023,65600.0000,  -,  -,100,"
           "656.00,1000,10,1.00,  -,  -,  -,Y\n"
           "IF,SENSEX23811FUT,11 Aug 2023,               -,,65407.25,65638.95,65300.00,65322.65,11 Aug 2023,65459.8438,  -,  -,"
           "1199,7848.64,0,-4810,-100.00,  -,  -,  -,Y\n")
CASH_OLD = ("SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,\n"
            "20MICRONS,EQ,38.3,38.85,37.7,38,38,37.85,50183,1913929.7,03-JUL-2017,250,INE144J01027,\n")
BSE_CASH_OLD = ("SC_CODE,SC_NAME,SC_GROUP,SC_TYPE,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,NO_TRADES,NO_OF_SHRS,NET_TURNOV,TDCLOINDI,"
                "ISIN_CODE,TRADING_DATE,FILLER2,FILLER3\n"
                "500002,ABB LTD.    ,A ,Q,1454.00,1470.95,1437.00,1448.65,1443.00,1451.10,522,71313,103695790.00,,INE117A01022,"
                "03-Jul-17,,\n")
PAGE = b'<!DOCTYPE html><html lang="en"><head><title>BSE</title></head><body>' + b"x" * 16000


def zipped(text: str, name: str = "file.csv") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(name, text)
    return out.getvalue()


class Derivatives(unittest.TestCase):
    def rows(self, exchange: str, day: date, text: str) -> dict[str, dict]:
        rows = official.parse(exchange, "fo", day, zipped(text)).to_dicts()
        return {str(Contract(r["underlying"], r["expiry"], r["strike"], r["right"])): r for r in rows}

    def test_nse_volume_in_lots_becomes_units(self):
        row = self.rows("nse", date(2024, 1, 2), NSE_FO)["ESCORTS 20240125 3150 CE"]
        self.assertEqual((row["volume"], row["lot"], row["oi"]), (197 * 275, 275, 31075))
        self.assertEqual((row["kind"], row["high"], row["low"], row["last"]), ("options", 5015, 2645, 2885))

    def test_bse_volume_is_in_units_already(self):
        row = self.rows("bse", date(2026, 12, 23), BSE_FO)["SENSEX 20261224 85000 PE"]
        self.assertEqual((row["volume"], row["lot"]), (2000, 20))

    def test_the_new_bse_layout_gives_the_index_as_the_close_on_expiry_day_too(self):
        expiring = BSE_FO.replace("2026-12-23", "2026-12-24")
        self.assertEqual(self.rows("bse", date(2026, 12, 24), expiring)["SENSEX 20261224 85000 PE"]["close"], None)
        self.assertEqual(self.rows("bse", date(2026, 12, 23), BSE_FO)["SENSEX 20261224 85000 PE"]["close"], 8000)

    def test_a_contract_that_did_not_trade_has_no_prices(self):
        row = self.rows("nse", date(2024, 1, 2), NSE_FO)["ESCORTS 20240229 3150 PE"]
        self.assertEqual((row["volume"], row["open"], row["high"], row["low"], row["last"]), (0, None, None, None, None))

    def test_a_future_has_no_strike_and_no_right(self):
        self.assertEqual(self.rows("nse", date(2024, 1, 2), NSE_FO)["NIFTY 20240125"]["kind"], "futures")

    def test_the_old_nse_layout_without_lot_sizes(self):
        rows = self.rows("nse", date(2018, 10, 10), NSE_OLD)
        self.assertEqual({r["lot"] for r in rows.values()}, {3000})
        self.assertEqual(rows["SBIN 20181025"]["volume"], 3_000_000)
        self.assertEqual(rows["SBIN 20181025 262.5 PE"]["strike"], 26250)

    def test_a_future_traded_only_as_a_leg_of_a_spread_has_a_lot_but_no_prices(self):
        spread = NSE_OLD + "FUTSTK,JSWSTEEL,27-Dec-2018,0,XX,0,0,0,362.85,362.85,1,10.88,18000,3000,10-OCT-2018,\n"
        row = self.rows("nse", date(2018, 10, 10), spread)["JSWSTEEL 20181227"]
        self.assertEqual((row["lot"], row["volume"], row["oi"]), (3000, 3000, 18000))
        self.assertEqual([row[name] for name in ("open", "high", "low")], [None] * 3)
        self.assertEqual(row["settle"], 36285)

    def test_a_year_of_two_digits_which_a_few_old_files_have(self):
        short = NSE_OLD.replace("-2018", "-18")
        self.assertNotEqual(short, NSE_OLD)
        self.assertEqual(self.rows("nse", date(2018, 10, 10), short), self.rows("nse", date(2018, 10, 10), NSE_OLD))

    def test_a_thin_month_whose_open_interest_is_all_even_lots_still_gives_the_lot(self):
        thin = NSE_OLD + ("OPTSTK,SBIN,27-Dec-2018,260,CE,8,12,6,10,10,2,16.14,12000,6000,10-OCT-2018,\n"
                          "OPTSTK,SBIN,29-Nov-2018,260,CE,0,0,0,10,10,0,0,6000,0,10-OCT-2018,\n")
        self.assertEqual({r["lot"] for r in self.rows("nse", date(2018, 10, 10), thin).values()}, {3000})

    def test_the_old_bse_layout_whose_close_is_the_index_on_expiry_day(self):
        rows = self.rows("bse", date(2023, 8, 11), BSE_OLD)
        self.assertEqual(rows["SENSEX 20230811 65300 PE"]["close"], None)
        self.assertEqual(rows["SENSEX 20230818 65300 CE"]["close"], 35000)
        self.assertEqual(rows["SENSEX 20230811 65300 PE"]["high"], 9885)
        self.assertEqual(rows["SENSEX 20230811"]["volume"], 11990)
        self.assertEqual({r["lot"] for r in rows.values()}, {10})


class Shares(unittest.TestCase):
    def test_each_layout_gives_the_same_columns(self):
        udiff = UDIFF + ("2026-12-23,2026-12-23,CM,BSE,STK,500002,INE117A01022,ABB,A,,,,,ABB INDIA LIMITED,7499.90,7560.00,7469.85,"
                         "7560.00,7560.00,7514.90,,7571.54,,,48262,360894701.00,544,F1,1,,,,,\n")
        nse = official.parse("nse", "cash", date(2017, 7, 3), zipped(CASH_OLD)).to_dicts()[0]
        old = official.parse("bse", "cash", date(2017, 7, 3), zipped(BSE_CASH_OLD)).to_dicts()[0]
        new = official.parse("bse", "cash", date(2026, 12, 23), zipped(udiff)).to_dicts()[0]
        self.assertEqual((nse["isin"], nse["underlying"], nse["series"], nse["close"], nse["volume"]),
                         ("INE144J01027", "20MICRONS", "EQ", 3800, 50183))
        self.assertEqual((old["isin"], old["code"], old["close"], old["volume"]), ("INE117A01022", "500002", 144865, 71313))
        self.assertEqual((new["isin"], new["code"], new["underlying"], new["close"]), ("INE117A01022", "500002", "ABB", 756000))
        self.assertEqual(list(nse), list(new))


class DamagedShares(unittest.TestCase):
    """BSE's own files of 14 Dec 2017, without a date column, and of 7 Feb and 15 Jul 2022, with text lost in the middle."""
    DAY = date(2017, 7, 3)
    BROKEN = ("531240,SHAMROCK IND,XT,Q,6.53,6.90,6.53,6.55,6.53,6.87,4,1060,6942.00,,INE540108,TIAANC      ,X ,Q,8.00,8.20\n"
              "6010.00,,INE802B01019,03-Jul-17,,\n")

    def test_a_file_without_dates_goes_by_its_name(self):
        undated = zipped(BSE_CASH_OLD.replace("TRADING_DATE", "FILLER1").replace("03-Jul-17", ""), "EQ_ISINCODE_030717.CSV")
        self.assertEqual(official.parse("bse", "cash", self.DAY, undated)["code"].to_list(), ["500002"])
        with self.assertRaisesRegex(ValueError, "2017-07-03"):
            official.parse("bse", "cash", date(2017, 7, 4), undated)

    def test_a_few_broken_rows_are_left_out(self):
        rows = official.parse("bse", "cash", self.DAY, zipped(BSE_CASH_OLD + self.BROKEN))
        self.assertEqual(rows["code"].to_list(), ["500002"])

    def test_a_share_without_an_isin_is_not_a_broken_row(self):
        rows = official.parse("bse", "cash", self.DAY, zipped(BSE_CASH_OLD.replace("INE117A01022", "")))
        self.assertEqual(rows["code"].to_list(), ["500002"])

    def test_a_file_of_many_broken_rows_is_refused(self):
        with self.assertRaises(Failed):
            official.checked("bse", "cash", self.DAY, zipped(BSE_CASH_OLD + self.BROKEN * 3))


class Content(unittest.TestCase):
    def test_a_web_page_is_no_file(self):
        with self.assertRaisesRegex(Failed, "web page"):
            official.checked("bse", "fo", date(2026, 12, 25), PAGE)

    def test_another_days_file_is_refused(self):
        with self.assertRaisesRegex(Failed, "2024-01-02"):
            official.checked("nse", "fo", date(2024, 1, 3), zipped(NSE_FO))

    def test_a_cut_short_file_is_refused(self):
        with self.assertRaises(Failed):
            official.checked("nse", "fo", date(2024, 1, 2), zipped(NSE_FO)[:-60])

    def test_a_plain_csv_is_kept_zipped(self):
        kept = official.checked("bse", "fo", date(2026, 12, 23), BSE_FO.encode())
        self.assertEqual(official.text(kept), BSE_FO.encode())


class Downloading(unittest.TestCase):
    """Three days: a session, a holiday and a session the exchange's F&O file of which can't be had at first."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.asked = Path(folder.name), []
        self.broken = {("fo", date(2024, 1, 4))}

    def get(self, url: str) -> bytes | None:
        self.asked.append(url)
        segment = "cash" if "/cm/" in url or "EQUITIES" in url else "fo"
        for day in (date(2024, 1, 2), date(2024, 1, 4)):
            if f"{day:%Y%m%d}" in url and (segment, day) not in self.broken:
                text = NSE_FO.replace("2024-01-02", f"{day}") if segment == "fo" else UDIFF + (
                    f"{day},{day},CM,NSE,STK,1,INE144J01027,20MICRONS,EQ,,,,,X,1.00,2.00,1.00,2.00,2.00,1.00,,2.00,,,5,9.00,1,F1,1,,,,,\n")
                return zipped(text)
        return None

    def download(self):
        return official.download(self.root, "nse", {"cash": date(2024, 1, 2), "fo": date(2024, 1, 2)}, date(2024, 1, 4),
                                 today=date(2024, 2, 1), get=self.get)

    def test_a_holiday_is_told_from_a_missing_file_and_only_the_missing_one_is_asked_for_again(self):
        self.assertEqual(self.download(), [("fo", date(2024, 1, 4))])
        self.assertEqual(official.sessions(self.root, "nse"), [date(2024, 1, 2), date(2024, 1, 4)])
        self.asked.clear()
        self.broken.clear()
        self.assertEqual(self.download(), [])
        self.assertTrue(self.asked and all("20240104" in url and "/fo/" in url for url in self.asked), self.asked)

    def test_a_recent_day_without_a_file_is_not_yet_a_holiday(self):
        official.download(self.root, "nse", {"cash": date(2024, 1, 2)}, date(2024, 1, 3), today=date(2024, 1, 3), get=self.get)
        self.asked.clear()
        official.download(self.root, "nse", {"cash": date(2024, 1, 2)}, date(2024, 1, 3), today=date(2024, 1, 3), get=self.get)
        self.assertTrue(any("20240103" in url for url in self.asked))


class Symbols(unittest.TestCase):
    def test_weekly_and_monthly_names(self):
        for contract, monthly, name in (
                (Contract("NIFTY", "20240307", 2_150_000, "PE"), False, "NIFTY2430721500PE"),
                (Contract("NIFTY", "20231005", 1_950_000, "CE"), False, "NIFTY23O0519500CE"),
                (Contract("NIFTY", "20250327", 2_300_000, "CE"), True, "NIFTY25MAR23000CE"),
                (Contract("SENSEX", "20261224", 8_500_000, "PE"), False, "SENSEX26D2485000PE"),
                (Contract("SBIN", "20181025", 26_250, "PE"), True, "SBIN18OCT262.5PE"),
                (Contract("SBIN", "20250327"), True, "SBIN25MARFUT")):
            self.assertEqual(symbol(contract, monthly), name)


if __name__ == "__main__":
    unittest.main()
