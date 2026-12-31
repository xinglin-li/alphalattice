"""A table no line of the product names, as the file that declares it, and that file moved."""

from __future__ import annotations

TIDES = """\
apiVersion: v3.2.0
kind: DataContract
id: tide
version: "1"
status: active
schema:
  - name: tide
    physicalType: table
    dataGranularityDescription: The height of the water at one port on one day.
    properties:
      - name: port
        physicalType: VARCHAR
        primaryKey: true
        primaryKeyPosition: 1
        required: true
        description: The port.
      - name: day
        physicalType: DATE
        primaryKey: true
        primaryKeyPosition: 2
        required: true
        description: The day.
      - name: height
        physicalType: DOUBLE
        description: The height of the water.
        customProperties: [{property: unit, value: metres}]
      - name: printed_on
        physicalType: DATE
        required: true
        description: The day the harbour printed it.
    quality:
      - {id: below_the_sea_bed, type: custom, engine: alphalattice, implementation: height > -20}
    customProperties:
      - {property: knownFrom, value: printed_on}
      - {property: knownLagSeconds, value: 3600}
      - {property: marketClose, value: false}
      - {property: judgedBy, value: printed_on}
      - {property: source, value: HARBOUR}
  - name: tides
    physicalType: view
    description: One row a port and day, the height of its water.
    synonyms: [{synonym: water}]
    customProperties:
      - {property: days, value: [day, day]}
      - {property: marks, value: {unsaid: [height]}}
      - property: asks
        value:
          - question: How high was the water?
            statement: SELECT port, day, height FROM tides ORDER BY day
slaProperties:
  - {property: retention, value: forever}
"""
"""A table no line of the product names: the height of the water at a port on a day."""

RAISED = ('version: "1"', 'version: "2"')
WIDER = (
    "    quality:",
    "      - {name: gauge, physicalType: VARCHAR, description: The gauge.}\n    quality:",
)
"""The file with one column more, which a row may lack."""
BACKWARDS = (
    "      - property: asks",
    "      - property: statement\n"
    "        value: SELECT height, known_day, day, printed_on, port FROM tide_known"
    " WHERE visible_to IS NULL\n"
    "      - property: asks",
)
"""The view's own statement, which gives its columns in another order than the file lists them."""
CHOSEN = (
    "    synonyms: [{synonym: water}]\n",
    "    synonyms: [{synonym: water}]\n    properties:\n"
    "      - {name: height, description: How high.}\n"
    "      - {name: day, description: The day.}\n"
    "      - {name: port, description: Where.}\n"
    "      - {name: printed_on, description: When it was printed.}\n",
)
"""The view's columns named by the file, which leaves the day each row was known to the store."""

CLOSES = (
    ("name: port\n        physicalType: VARCHAR", "name: listing_id\n        physicalType: UUID"),
    ("value: 3600", "value: 0"),
    ("marketClose, value: false", "marketClose, value: true"),
    ("SELECT port, day", "SELECT listing_id, day"),
)
"""A height a listing stands by, public at the close of its own market's day."""


def changed(text: str, *moves: tuple[str, str]) -> str:
    """The file with the first of each `was` made `now`."""
    for was, now in moves:
        assert was in text, was
        text = text.replace(was, now, 1)
    return text
