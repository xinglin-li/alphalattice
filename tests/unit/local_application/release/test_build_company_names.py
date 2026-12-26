"""Offline replay of a saved Wikidata answer with synthetic rows."""

import json
from collections import Counter

import pytest
from scripts.release.build_company_names import READ_BY_EYE, build_names

TEST_SOURCE = "scripts/release/build_company_names.py"
SIMPLIFIED = str.maketrans("臺灣儲記憶體邊項", "台湾储记忆体边项")

WIKIDATA_ANSWER = """{
  "results": {
    "bindings": [
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q1"},
        "cik": {"type": "literal", "value": "1"},
        "label": {"type": "literal", "xml:lang": "zh-hans", "value": "示例股份有限公司"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q1"},
        "cik": {"type": "literal", "value": "1"},
        "label": {"type": "literal", "xml:lang": "zh-cn", "value": "次选公司"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q1"},
        "cik": {"type": "literal", "value": "1"},
        "label": {"type": "literal", "xml:lang": "zh", "value": "第三項"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q2"},
        "cik": {"type": "literal", "value": "2"},
        "label": {"type": "literal", "xml:lang": "zh-cn", "value": "地区有限公司"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q3"},
        "cik": {"type": "literal", "value": "3"},
        "label": {"type": "literal", "xml:lang": "zh", "value": "臺灣科技公司"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q4"},
        "cik": {"type": "literal", "value": "4"},
        "label": {"type": "literal", "xml:lang": "zh", "value": "甲公司"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q5"},
        "cik": {"type": "literal", "value": "5"},
        "label": {"type": "literal", "xml:lang": "zh", "value": "ASCII only"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q6"},
        "cik": {"type": "literal", "value": "6"},
        "label": {"type": "literal", "xml:lang": "zh-cn", "value": "左边"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q7"},
        "cik": {"type": "literal", "value": "0000000006"},
        "label": {"type": "literal", "xml:lang": "zh", "value": "右邊"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q8"},
        "cik": {"type": "literal", "value": "7"},
        "label": {"type": "literal", "xml:lang": "zh-cn", "value": "重名公司"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q9"},
        "cik": {"type": "literal", "value": "0000000007"},
        "label": {"type": "literal", "xml:lang": "zh", "value": "重名"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q10"},
        "cik": {"type": "literal", "value": "broken"},
        "label": {"type": "literal", "xml:lang": "zh", "value": "不可用"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q11"},
        "cik": {"type": "literal", "value": "8"},
        "label": {"type": "literal", "xml:lang": "en", "value": "English"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q12"},
        "cik": {"type": "literal", "value": "9"},
        "label": {"type": "literal", "xml:lang": "zh-hans", "value": "記憶體公司"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q12"},
        "cik": {"type": "literal", "value": "9"},
        "label": {"type": "literal", "xml:lang": "zh", "value": "存儲科技公司"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q13"},
        "cik": {"type": "literal", "value": "10"},
        "label": {"type": "literal", "xml:lang": "zh-cn", "value": "广场 (支付服务)"}
      },
      {
        "item": {"type": "uri", "value": "http://www.wikidata.org/entity/Q14"},
        "cik": {"type": "literal", "value": "882835"},
        "label": {"type": "literal", "xml:lang": "zh-cn", "value": "旗下子公司"}
      }
    ]
  }
}"""


@pytest.mark.proves("local_application.wikidata_labels_are_selected_by_cik")
def test_saved_wikidata_labels_by_cik() -> None:
    answer = json.loads(WIKIDATA_ANSWER)
    names, omitted = build_names(answer, lambda name: name.translate(SIMPLIFIED))
    read = {cik: name for cik, name in READ_BY_EYE.items() if name is not None}
    assert "0000882835" not in names and names.items() >= read.items()
    assert {cik: name for cik, name in names.items() if cik not in read} == {
        "0000000001": "示例",
        "0000000002": "地区",
        "0000000003": "台湾科技",
        "0000000004": "甲公司",
        "0000000007": "重名",
        "0000000009": "存储科技",
    }
    assert Counter(row["reason"] for row in omitted) == {
        "lower_priority_label": 2,
        "conflicting_cik": 2,
        "no_chinese_character": 1,
        "duplicate_name": 1,
        "invalid_cik": 1,
        "unsupported_language": 1,
        "not_simplified": 1,
        "bracket_or_gloss": 1,
        "read_by_eye": 1,
    }
    assert len(names) - len(read) + len(omitted) == len(answer["results"]["bindings"])
