"""The shipped Chinese company names, held whole against the rule that chose them."""

import json
from pathlib import Path

import pytest
from scripts.release.build_company_names import READ_BY_EYE, fault, followed

from alphalattice.foundation.market_data_ops.sources.filings import (
    NASDAQ_100_LIST,
    shipped_fund_filings,
)

TEST_SOURCE = "src/alphalattice/interface/local_application/company_names.py"
TEST_SCOPE = "whole-tree"
TABLE = Path(__file__).parents[2] / Path(TEST_SOURCE).with_name("company_names_zh.json")


@pytest.mark.proves("local_application.shipped_company_names_are_ones_a_person_reads")
def test_every_shipped_name_is_chinese_and_bears_no_gloss() -> None:
    """Each name is Chinese without a bracket, and as a reader put it right."""
    names = json.loads(TABLE.read_text(encoding="utf-8"))["names"]
    assert {cik: name for cik, name in names.items() if fault(name)} == {}
    assert {cik: names.get(cik) for cik in READ_BY_EYE} == READ_BY_EYE
    assert names["0000723125"] == "美光科技" and "0001512673" not in names
    assert followed(names) == names and names["0002115436"] == "埃克森美孚"


NUMBERS = """
AAPL:320193 ABNB:1559720 ADBE:796343 ADI:6281 ADP:8670 ADSK:769397 AEP:4904 ALAB:1736297
ALNY:1178670 AMAT:6951 AMD:2488 AMGN:318154 AMZN:1018724 APP:1751008 ARM:1973239 ASML:937966
AVGO:1730168 AXON:1069183 BKNG:1075531 BKR:1701605 CCEP:1650107 CDNS:813672 CEG:1868275
CMCSA:1166691 COST:909832 CPRT:900075 CRWD:1535527 CRWV:1769628 CSCO:858877 CSX:277948
CTAS:723254 DASH:1792789 DDOG:1561550 DXCM:1093557 EXC:1109357 FANG:1539838 FAST:815556
FER:1468522 FTNT:1262039 GEHC:1932393 GILD:882095 GOOG:1652044 GOOGL:1652044 HON:773840
HONA:2089271 IDXX:874716 INTC:50863 INTU:896878 ISRG:1035267 KDP:1418135 KLAC:319201
LIN:1707925 LITE:1633978 LRCX:707549 MAR:1048286 MCHP:827054 MDLZ:1103982 MELI:1099590
META:1326801 MNST:865752 MPWR:1280452 MRVL:1835632 MSFT:789019 MSTR:1050446 MU:723125
NBIS:1513845 NFLX:1065280 NVDA:1045810 NXPI:1413447 ODFL:878927 ORLY:898173 PANW:1327567
PAYX:723531 PCAR:75362 PDD:1737806 PEP:77476 PLTR:1321655 PYPL:1633917 QCOM:804328 REGN:872589
RKLB:1819994 ROP:882835 ROST:745732 SBUX:829224 SHOP:1594805 SNDK:2023554 SNPS:883241
SPCX:1181412 STX:1137789 TER:97210 TMUS:1283699 TRI:1075124 TSLA:1318605 TTWO:946581 TXN:97476
VRTX:875320 WBD:1437107 WDAY:1327811 WDC:106040 WMT:104169 XEL:72903
"""
"""The SEC's number of each company on the newest list the product ships."""
ENGLISH = """
ADBE ADP ADSK ALAB APP ARM AXON BKNG CCEP CDNS CEG CRWD CRWV DASH DDOG FAST FER FTNT GEHC GOOG
GOOGL HONA INTU KDP LITE META MPWR MRVL MSTR NBIS PDD PYPL RKLB ROP SHOP SNDK TTWO WBD
"""
"""Those of them written in English for a Chinese reader: each has no Chinese name in use that a
reader has confirmed. One that gains a name leaves this list."""


@pytest.mark.proves("local_application.shipped_company_names_are_ones_a_person_reads")
def test_each_company_of_the_shipped_list_without_a_chinese_name_is_told() -> None:
    """A company new to the list, or one whose name was lost with its number, shows here."""
    numbers = dict(one.split(":") for one in NUMBERS.split())
    names = json.loads(TABLE.read_text(encoding="utf-8"))["names"]
    newest = shipped_fund_filings(NASDAQ_100_LIST)[-1]
    assert {member.source["ticker"] for member in newest.members} == numbers.keys()
    without = {ticker for ticker, cik in numbers.items() if cik.zfill(10) not in names}
    assert without == set(ENGLISH.split())
