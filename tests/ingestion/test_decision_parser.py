"""Decision and summons parser. One hand-written text per layout difference (invented facts and
names, the real layout), then the corpus test over the cached fixture PDFs."""

import pytest

from src.ingestion.parsers.decision import (
    Car,
    ParseError,
    body,
    doc_number,
    parse_decision,
    parse_summons,
)
from tests.ingestion.corpus import FIXTURES, fixture_text, ids

CLOSING = """Competitors are reminded that they have the right to appeal certain decisions of the
Stewards, in accordance with Article 15 of the FIA International Sporting Code and
Chapter 4 of the FIA Judicial and Disciplinary Rules, within the applicable time limits.
Decisions of the Stewards are taken independently of the FIA and are based solely
on the relevant regulations, guidelines and evidence presented.
Anna Example Bruno Example
"""

DECISION_2026 = (
    """2026 EXAMPLE GRAND PRIX
05 - 07 June 2026
From The Stewards
To The Team Manager,
Example Racing F1 Team
Document 80
Date 07 June 2026
Time 18:23
The Stewards, having received a report from the Race Director, summoned (documents 68 & 69),
heard from the driver and team representatives, have considered the following matter and
determine the following:
No / Driver 12 - Ada Example
Competitor Example Racing F1 Team
Time 15:36
Session Race
Fact Car 12 was released into the path of Car 43.
Infringement Breach of Article B1.6.2a of the FIA F1 Regulations.
Decision 5 second time penalty.
Reason The Stewards reviewed video evidence.
Time and again the team was warned.
"""
    + CLOSING
)

# 2022 and early 2023: `Offence` label, and a first line that is not the event name
OFFENCE_2022 = (
    """Document 33
Date 20 November 2022
Time 18:21
2022 EXAMPLE GRAND PRIX
From The Stewards
To The Team Manager,
Example F1 Team
The Stewards, having received a report from the Race Director, have considered the following
matter and determine
the following:
No / Driver 47 – Max Example
Competitor Example F1 Team
Time 18:01
Session Race
Fact Collision between Car 47 and Car 6.
Offence Breach of Article 2 d) Chapter IV Appendix L of the FIA International
Sporting Code.
Decision 5 second time penalty.
2 penalty points (total of 3 for the 12 month period).
Reason The driver of Car 47 braked too late.

The Stewards
"""
    + CLOSING
)

# Monaco 2026: each label on its own line, the value two lines below; Canada 2023: `Infringment`
LABEL_ON_ITS_OWN_LINE = (
    """2026 EXAMPLE GRAND PRIX
Document 93
Date 07 June 2026
The Stewards, having received a report from the Race Director, have considered the following
matter and determine the following:

No / Driver 
 
63 - Ben Example 
Competitor 
 
Example Team 
Time 
 
16:22 
Session Race 
 
Fact 
 
Failure to serve a penalty during a pit stop. 
Infringment 
 
Breach of Article B1.9.6b.iii of the FIA F1 Regulations. 
 
Decision 
 
Drive through penalty. 
 
Reason The Stewards reviewed video evidence.
"""
    + CLOSING
)

# Deleted lap times, 2022: the table header starts with "Decision", and cell fragments
DELETED_LAP_TIMES_2022 = (
    """2022 EXAMPLE GRAND PRIX
From The Stewards      Document  35 
To All Officials, All Teams     Date  20 November 2022 
The Stewards, having received a report from the Race Director, have considered the following matter 
and determine the following: 
Session Race 
Fact The cars below did not use the track at turn 1 & 3. 
Decision Car Driver Competitor Offence 
time 
Lap 
Time 
1 (T1) 47 Max Example Example F1 Team 17:04:59 1:33.725 
2 (T3) 5 Carl Sample Sample Racing 17:15:04 1:32.654 
3 (T1) 47 Max Example Example F1 Team 17:20:10 1:32.023 
4 (T16) 10 Dan Test Test Team 17:29:56 
Next Lap 
1:31.018 
Offence Breach of Appendix L Ch IV Article 2 c) of the FIA International Sporting Code 
and Article 33.3 of the FIA Formula One Sporting Regulations. 
Decision Lap times shown disallowed in accordance with Article 12.4.1 e) of the FIA 
International Sporting Code. 
Reason The cars left the track. 
"""
    + CLOSING
)

# 2023 to 2026 tables: row, turn, car; rows broken over lines; and penalties after the race
DELETED_LAP_TIMES_2023 = (
    """2023 EXAMPLE GRAND PRIX
From The Stewards      Document 74 
The Stewards, having received a report from the Race Director, have considered the following matter 
and determine the following: 
Session Race 
Fact The cars below did not use the track at turns 9 and 10. 
No. Tur
n 
Car Driver Competitor Time of Day Lap Time 
1 10 14 Eva Example Example Team 15:09:16 
NEXT 
1:11.892 
 9 22 Finn Sample Sample Team 15:14:05 1:11.534 
17 
 
10 2 Gus Test Test Racing 15:15:21 
Infringement Breach of Article 33.3 of the FIA Formula One Sporting Regulations. 
Decision Deletion of the lap times shown in accordance with Article 12.4.1.e of the FIA 
 International Sporting Code. 
Note """
    + CLOSING
)

PENALTIES_AFTER_THE_RACE = (
    """2023 EXAMPLE GRAND PRIX
Document 75
The Stewards, having received a report from the Race Director, have considered the following matter
and determine the following:
Session Race
Fact Leaving the track without a justifiable reason multiple times.
Infringement Breach of Article 33.3 of the FIA Formula One Sporting Regulations.
Decision Penalties below imposed after the race, added to elapsed race time.
No No / Driver Competitor Penalty
1 55 – Eva Example Example Team 10 second time penalty
2 31 – Finn Sample Sample Team 5 second time penalty
3 31 – Finn Sample Sample Team 10 second time penalty
Reason Penalties have been applied as follows.
"""
    + CLOSING
)

AGAINST_A_TEAM = (
    """Document 12
The Stewards, having received a report from the Race Director, have considered the following
matter and determine the following:
Competitor Example Racing
Time 14:00
Session Practice 1
Fact The team did not attend the media session.
Infringement Breach of Article 19.1 of the FIA Formula One Sporting Regulations.
Decision The competitor (Example Racing) is fined €5,000.
Reason The team gave no reason.
"""
    + CLOSING
)

SUMMONS = """From The Stewards
To The Team Manager,
Example Team
Document 19
Date 19 November 2022
Time 15:31
2022 EXAMPLE GRAND PRIX
The driver and team representative are required to report to the Stewards at 16:00 in relation
to the incident below:
The Stewards
No / Driver 44 - Hal Example
Reason Allegedly failing to comply with a red flag – Alleged breach of Article 2.5.4.1
b) of Appendix H of the International Sporting Code.
Anna Example Bruno Example
"""


def test_header_and_fields_of_a_2026_decision():
    parsed = parse_decision(DECISION_2026)
    assert parsed.doc_number == 80 and parsed.doc_date == "07 June 2026"
    assert parsed.fields == {
        "no_driver": "12 - Ada Example",
        "competitor": "Example Racing F1 Team",
        "time": "15:36",  # the incident, not the time of the document
        "session": "Race",
        "fact": "Car 12 was released into the path of Car 43.",
        "infringement": "Breach of Article B1.6.2a of the FIA F1 Regulations.",
        "decision": "5 second time penalty.",
        # a label word inside the text ("Time and again") is not a label
        "reason": "The Stewards reviewed video evidence. Time and again the team was warned.",
    }
    assert parsed.cars == [Car(12, "Ada Example", "Example Racing F1 Team")]


def test_the_closing_text_never_reaches_a_field():
    parsed = parse_decision(DECISION_2026)
    assert all("Article 15" not in value for value in parsed.fields.values())
    assert "Competitors are reminded" not in body(DECISION_2026)


def test_offence_label_and_a_first_line_that_is_not_the_event():
    parsed = parse_decision(OFFENCE_2022)
    assert parsed.doc_number == 33
    assert parsed.get("infringement").startswith("Breach of Article 2 d) Chapter IV Appendix L")
    assert parsed.get("decision") == (
        "5 second time penalty. 2 penalty points (total of 3 for the 12 month period)."
    )
    assert parsed.get("reason") == "The driver of Car 47 braked too late."  # no page footer
    assert parsed.cars == [Car(47, "Max Example", "Example F1 Team")]  # en dash


def test_labels_on_their_own_line_and_the_infringment_typo():
    parsed = parse_decision(LABEL_ON_ITS_OWN_LINE)
    assert parsed.get("time") == "16:22"
    assert parsed.get("infringement") == "Breach of Article B1.9.6b.iii of the FIA F1 Regulations."
    assert parsed.get("decision") == "Drive through penalty."
    assert parsed.cars == [Car(63, "Ben Example", "Example Team")]


def test_a_2022_table_header_is_not_the_decision_field():
    parsed = parse_decision(DELETED_LAP_TIMES_2022)
    assert parsed.doc_number == 35
    assert parsed.get("decision").startswith("Lap times shown disallowed")
    assert parsed.get("fact") == "The cars below did not use the track at turn 1 & 3."
    assert parsed.get("infringement").endswith("FIA Formula One Sporting Regulations.")
    assert parsed.cars == [Car(47), Car(5), Car(10)]  # one row per car


def test_2023_table_with_broken_rows_and_a_broken_header():
    parsed = parse_decision(DELETED_LAP_TIMES_2023)
    assert parsed.cars == [Car(14), Car(22), Car(2)]
    assert parsed.get("fact") == "The cars below did not use the track at turns 9 and 10."
    assert parsed.get("decision").endswith("International Sporting Code.")


def test_penalties_after_the_race_keep_the_table_out_of_the_decision():
    parsed = parse_decision(PENALTIES_AFTER_THE_RACE)
    assert parsed.get("decision") == (
        "Penalties below imposed after the race, added to elapsed race time."
    )
    assert parsed.cars == [Car(55), Car(31)]


def test_a_decision_against_a_team_has_one_row_with_only_the_competitor():
    assert parse_decision(AGAINST_A_TEAM).cars == [Car(None, None, "Example Racing")]


def test_a_decision_without_a_decision_field_is_a_parse_failure():
    with pytest.raises(ParseError, match="Decision field"):
        parse_decision(DECISION_2026.replace("Decision 5 second", "Outcome 5 second"))


def test_the_number_comes_from_the_header_not_from_the_body():
    text = "Document 62\nThe Stewards ... in respect of Document 45, breach of Article 2 d)"
    assert doc_number(text) == 62


def test_summons():
    parsed = parse_summons(SUMMONS)
    assert parsed.doc_number == 19
    assert parsed.cars == [Car(44, "Hal Example", None)]
    assert parsed.get("reason").startswith("Allegedly failing to comply with a red flag")


# --- no `Decision` field (2022) ---

HEADER_2022 = """From The Stewards
To The Team Manager,
Example F1 Team
Document 51
Date 09 April 2022
Time 19:56
2022 EXAMPLE GRAND PRIX
7 - 10 April 2022
"""

PERMISSION_TO_START = (
    HEADER_2022
    + """The Stewards have received a request from Example F1 Team to allow Car
18 to start the race despite failing to set a qualifying time in Q1.
In accordance with Article 42.2 of the FIA Formula One Sporting Regulations, the Stewards grant
permission for Car 18, Ada Example, to start the race, as the driver has set satisfactory times in
practice at this Event.
"""
    + CLOSING
)

MORE_TIME = (
    HEADER_2022
    + """Car 20 - Ben Example
The Stewards, having received a request from Example F1 Team, agree to extend the time specified in
Article 38.2 a) i) of the FIA Formula One Sporting Regulations by 1 hour.
"""
    + CLOSING
)

CHANGE_OF_SCHEDULE = """From The Stewards
To All Teams, All Officials
Document 21
Date 02 September 2022
Time 17:37
2022 EXAMPLE GRAND PRIX
Note to Teams
Under the authority of Art. 11.9.3.b of the International Sporting Regulations, the Stewards hereby
approve the change to the schedule, all activities are delayed by 15 minutes.

The Stewards
Anna Example Bruno Example
"""

DOUBLE_YELLOW = (
    """From The Stewards
To All Teams, All Officials
Document 41
Date 03 September 2022
Time 17:45
2022 EXAMPLE GRAND PRIX
The Stewards
Title Qualifying deleted lap times - Double Yellow
Enclosed DOC 41.pdf
From The Stewards      Document 41
To All Officials, All Teams     Date  03 September 2022
        Time  17:45
The lap time set by the cars that went through the double waved yellow flag zone will be cancelled
as detailed in the Race Director’s Event Notes (Document 29):
Session Qualifying
Fact  Lap time cancelled.
The cars passed through a double yellow sector.

Decision Car Driver Competitor Offence
time
Lap
Time
1 63 Ada Example Example F1 Team 16:06:32 1:11.264
2 (T7) 22 Ben Example Sample Racing 16:06:41 1:13.384

Note """
    + CLOSING
)


def test_permission_to_start_is_the_sentence_that_grants_it():
    parsed = parse_decision(PERMISSION_TO_START)
    assert parsed.doc_number == 51
    assert parsed.get("decision").startswith("In accordance with Article 42.2")
    assert parsed.get("decision").endswith("in practice at this Event.")
    assert parsed.get("fact").startswith("The Stewards have received a request")
    assert parsed.get("time") is None  # the time of the document is not the incident
    assert parsed.cars == [Car(18, "Ada Example", "Example F1 Team")]


def test_more_time_granted_to_a_team():
    parsed = parse_decision(MORE_TIME)
    assert parsed.get("decision").endswith("by 1 hour.")
    assert parsed.cars == [Car(20, "Ben Example", "Example F1 Team")]


def test_a_change_of_schedule_has_no_cars_and_no_signature():
    parsed = parse_decision(CHANGE_OF_SCHEDULE)
    assert parsed.get("decision").startswith("Under the authority of Art. 11.9.3.b")
    assert parsed.get("decision").endswith("delayed by 15 minutes.")
    assert parsed.cars == []


def test_lap_times_cancelled_under_a_double_yellow():
    parsed = parse_decision(DOUBLE_YELLOW)
    assert parsed.get("decision").startswith("The lap time set by the cars")
    assert parsed.get("session") == "Qualifying"
    assert parsed.get("time") is None  # nothing of the cover page
    assert parsed.cars == [Car(63), Car(22)]


def test_a_blank_line_inside_the_header_does_not_bring_the_cover_page_back():
    text = DOUBLE_YELLOW.replace("        Time  17:45", " \n        Time  17:45")  # Monaco 2026
    assert parse_decision(text).get("time") is None


# --- layouts of 2023 ---

TRAILING_HEADER = """The Stewards
From The Stewards
To All Teams, All Officials
Document 18
Date 17 November 2023
Time 00:45
Anna Example Bruno Example
"""

PROGRAMME = (
    """2023 EXAMPLE GRAND PRIX
Decision of the Stewards
In accordance with Article 11.9.3.o of the FIA International Sporting Code, having received a
request from the Clerk of the Course and in the interests of safety, we hereby modify the Official
Programme by extending the duration of Free Practice Session 2 by 30
minutes.
"""
    + TRAILING_HEADER
)

PERMISSION_107 = (
    """2023 EXAMPLE GRAND PRIX
The Stewards have received a request from Example F1 Team to allow car 2 to start the race.
In accordance with Article 39.3 of the FIA Formula One Sporting Regulations, the Stewards grant
permission for car 2, Ada Example, to start the race.
"""
    + CLOSING
    + """The Stewards
From The Stewards
To The Team Manager, Example F1 Team
Document 31
Date 01 April 2023
Time 17:55
Anna Example Bruno Example
"""
)

REASONED = (
    """Document 55
The Stewards, having received a report, have considered the following matter, and determine the
following:
Time 17:35
Session Race
Fact Spectators accessed the track.
Offence  Breach of Article 12.2.1.h of the FIA International Sporting Code.
Reasoned Decision
1. The Stewards heard from the Promoter.
Time was given to the Promoter.
2. The Promoter shall present a plan.
"""
    + CLOSING
)

COLON_LABELS = (
    """Document 47
The Stewards have considered the following matter and determine the following:
Team Principal: Mr Ben Example
Competitor: Example F1 Team
Fact: Certain comments were made.
Infringement: Breach of Article 12.2.1.k of the FIA International Sporting Code.
Decision: In relation to Article 12.2.1.k, a Reprimand.
Reason:
1. The words caused offence.
"""
    + CLOSING
)


def test_a_header_after_the_body_does_not_hide_it():
    parsed = parse_decision(PERMISSION_107)
    assert parsed.doc_number == 31
    assert parsed.get("decision").startswith("In accordance with Article 39.3")
    assert parsed.cars == [Car(2, "Ada Example", "Example F1 Team")]


def test_the_heading_decision_of_the_stewards_is_not_the_field():
    parsed = parse_decision(PROGRAMME)
    assert parsed.get("decision").startswith("In accordance with Article 11.9.3.o")
    assert parsed.get("decision").endswith("by 30 minutes.")  # no header, no names
    assert parsed.get("time") is None and parsed.cars == []


@pytest.mark.parametrize(
    ("text", "start"),
    [
        ("Having heard the team, the Stewards determine that;\n1. A breach.", "the Stewards det"),
        ("Having heard the team, the Stewards, determine that the rule applies.", "the Stewards,"),
        (
            "Under the authority of Article 11.9.3.q of the Code, the\nStewards amend Appendix 1.",
            "Under the authority",
        ),
        (
            "In accordance with Article 11.9.1 of the Code, the Stewards make the\nfollowing "
            "determination:\nThe days are different.",
            "In accordance with",
        ),
        (
            "Mr Example has recused himself. In accordance with Article 11.9.3.q of the Code, he "
            "will be replaced by Mr Sample.",
            "In accordance with",
        ),
    ],
)
def test_wordings_of_a_free_text_decision(text, start):
    assert parse_decision(f"{text}\n{TRAILING_HEADER}").get("decision").startswith(start)


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        (  # Sao Paulo 2024 doc 67
            "The Stewards, with the authority given to them under Article 11.9.3.r  of the FIA\n"
            "International Sporting Code, reduce the race distance to 69 laps.",
            "The Stewards, with the authority",
            "to 69 laps.",
        ),
        (  # Miami 2024 doc 5
            "The Stewards permit a curfew exemption for the representatives of Example F1\n"
            "Team involved in the right of review hearing.",
            "The Stewards permit",
            "review hearing.",
        ),
    ],
)
def test_free_text_that_opens_with_the_stewards(text, start, end):
    parsed = parse_decision(f"2024 EXAMPLE GRAND PRIX\n{text}\n{TRAILING_HEADER}")
    assert parsed.get("decision").startswith(start) and parsed.get("decision").endswith(end)
    assert parsed.cars == []


def test_a_change_of_driver_names_the_new_car():
    text = (
        HEADER_2022 + "In accordance with Article 32.2 of the Regulations, the Stewards grant\n"
        "permission for the driver, Ada Example, with the car number 40, to participate.\n"
    )
    assert parse_decision(text).cars == [Car(40, "Ada Example", "Example F1 Team")]


def test_a_reasoned_decision_is_kept_whole():
    parsed = parse_decision(REASONED)
    assert parsed.get("time") == "17:35"
    assert parsed.get("decision") == (
        "1. The Stewards heard from the Promoter. Time was given to the Promoter. "
        "2. The Promoter shall present a plan."
    )


def test_labels_with_a_colon():
    parsed = parse_decision(COLON_LABELS)
    assert parsed.get("decision") == "In relation to Article 12.2.1.k, a Reprimand."
    assert parsed.get("reason") == "1. The words caused offence."
    assert parsed.cars == [Car(None, None, "Example F1 Team")]


def test_a_table_row_can_name_a_place_of_the_track():
    text = DELETED_LAP_TIMES_2022.replace("(T1)", "(Pit Entry)").replace("(T3)", "(9)")
    parsed = parse_decision(text)
    assert parsed.cars == [Car(47), Car(5), Car(10)]
    assert parsed.get("decision").startswith("Lap times shown disallowed")


# --- layouts of 2025 ---


def test_permission_granted_without_citing_an_article():  # Azerbaijan doc 33
    parsed = parse_decision(
        "The Stewards have received a request from Example F1 Team to allow Car 31 to start the\n"
        "race.\nThe Stewards grant permission for Car 31, Ada Example to start the race.\n"
        "The Stewards\nFrom The Stewards\nTo The Team Manager,\nExample F1 Team\nDocument 33\n"
        "Date 20 September 2025\nTime 21:02\nAnna Example Bruno Example\n"
    )
    assert parsed.get("decision") == (
        "The Stewards grant permission for Car 31, Ada Example to start the race."
    )
    assert parsed.get("fact").startswith("The Stewards have received a request")
    assert parsed.cars == [Car(31, "Ada Example", "Example F1 Team")]


def test_the_stewards_decide_that_after_a_report():  # China doc 13
    text = (
        "The Stewards, having received a report from the FIA Technical Delegate (Document 7) that\n"
        "team personnel were within the circuit during the curfew period,\ndecide that the teams "
        "will not be required to utilise one of the exemptions.\n"
    )
    parsed = parse_decision(text + TRAILING_HEADER)
    assert parsed.get("decision").startswith("The Stewards, having received a report")
    assert parsed.get("decision").endswith("one of the exemptions.")


def test_a_label_without_a_space_before_its_value():  # Azerbaijan doc 31
    text = COLON_LABELS.replace("Infringement: Breach", "InfringementBreach")
    assert parse_decision(text).get("infringement").startswith("Breach of Article 12.2.1.k")


def test_numbered_decisions_and_the_competitor_they_penalise():  # Belgium doc 49
    decision = "Decision: In relation to Article 12.2.1.k, a Reprimand."
    numbered = (
        "Decision 1:\n \nDecision 2:\n \nCompetitor: Reprimand in relation to Article 34.8\n"
        " \nNo Further Action in relation to Causing a Collision"
    )
    parsed = parse_decision(COLON_LABELS.replace(decision, numbered))
    assert parsed.get("decision") == (
        "Competitor: Reprimand in relation to Article 34.8 "
        "No Further Action in relation to Causing a Collision"
    )
    assert parsed.get("competitor") == "Example F1 Team"
    assert parsed.get("reason") == "1. The words caused offence."


# --- layouts of 2026 ---

ELIGIBLE = """2026 EXAMPLE GRAND PRIX
In accordance with Article B2.4.3b of the FIA F1 Regulations, the Stewards determine the following
F1 Cars are eligible to start the Race:
 
1. 87 - Ada Example – Example F1 Team
2. 18 - Ben Example – Sample Racing
 
The F1 Cars will be placed on the grid in accordance with Article B2.5.4 of the FIA F1 Regulations.
"""


def test_a_list_of_cars_eligible_to_start():  # Spain doc 55, Singapore doc 71
    parsed = parse_decision(ELIGIBLE + CLOSING + TRAILING_HEADER)
    assert parsed.get("decision").startswith("F1 Cars are eligible to start the Race:")
    assert parsed.get("decision").endswith("of the FIA F1 Regulations.")
    assert parsed.cars == [
        Car(87, "Ada Example", "Example F1 Team"),
        Car(18, "Ben Example", "Sample Racing"),
    ]
    one = ELIGIBLE.replace("Cars are", "Car is").replace(
        "2. 18 - Ben Example – Sample Racing\n", ""
    )
    assert parse_decision(one.replace("1. 87", ".  87") + TRAILING_HEADER).cars == [
        Car(87, "Ada Example", "Example F1 Team")
    ]


@pytest.mark.parametrize(
    ("text", "start"),
    [
        (  # Australia doc 43: the permission inside a long sentence
            "Taking into account the reasons set out above, which the Stewards consider to be "
            "compelling, the\nStewards grant permission for Car 18, Ada Example, to start the "
            "Race.",
            "the Stewards grant permission",
        ),
        (  # Spain doc 31
            "The Stewards, exercising their authority given under Article 11.7.3.r of the FIA\n"
            "International Sporting Code, decided to temporarily stop Free Practice 3.",
            "The Stewards, exercising",
        ),
    ],
)
def test_free_text_wordings_of_2026(text, start):
    assert parse_decision(f"{text}\n{TRAILING_HEADER}").get("decision").startswith(start)


# --- found in the decisions stored as `other` (2026-12-20) ---


def test_a_withdrawal_approved_is_a_decision_on_the_car():  # Saudi Arabia 2022 doc 42
    text = (
        HEADER_2022
        + "The Stewards have received a request from the Example F1 Team, to withdraw Car 47 "
        "from the\nCompetition following the qualifying incident.\nThis request is approved. "
        "The grid positions will be determined in accordance with Article 42.4 of the\nFormula "
        "One Sporting Regulations.\n \nThe Stewards\nAda Example Ben Example\n"
    )
    parsed = parse_decision(text)
    assert parsed.get("decision").startswith("This request is approved.")
    assert parsed.get("fact").startswith("The Stewards have received a request")
    assert parsed.cars == [Car(47, None, "Example F1 Team")]


def test_a_table_of_cars_without_times():  # Austria 2022 doc 49
    text = HEADER_2022 + (
        "determine the following:\nSession Sprint\nFact The competitors below communicated "
        "during the formation lap at\n16:33.\n \nDecision Car Driver Competitor\n"
        "1 47 Ada Example Example F1 Team\n2 3 Ben Example Sample Racing\n"
        "Offence Alleged breach of Article 33.1 of the FIA Formula One Sporting Regulations.\n"
        "Decision No Further Action\nReason The messages were permitted.\n"
    )
    parsed = parse_decision(text)
    assert parsed.get("decision") == "No Further Action"
    assert parsed.get("fact").endswith("formation lap at 16:33.")
    assert parsed.cars == [Car(47), Car(3)]


# --- corpus ---------------------------------------------------------------------------------------

DECISIONS = [f for f in FIXTURES if f["status"] == "published" and f["expected"]["decision"]]
SUMMONSES = [
    f for f in FIXTURES if f["status"] == "published" and f["expected"]["kind"] == "summons"
]


def _expected_cars(decision):
    cars = decision["cars"]
    if all(set(c) == {"car"} for c in cars):  # a table: the corpus keeps only car numbers
        return "numbers", sorted(c["car"] for c in cars)
    return "cars", [Car(c["car"], c.get("driver"), c.get("competitor")) for c in cars]


@pytest.mark.parametrize("fixture", DECISIONS, ids=ids(DECISIONS))
def test_every_fixture_decision_gives_its_expected_fields(fixture):
    expected = fixture["expected"]
    parsed = parse_decision(fixture_text(fixture["id"]).norm)
    assert parsed.doc_number == expected["doc_number"]
    assert parsed.get("session") == expected["decision"]["session"]
    form, cars = _expected_cars(expected["decision"])
    got = sorted(c.car for c in parsed.cars) if form == "numbers" else parsed.cars
    assert got == cars


@pytest.mark.parametrize("fixture", SUMMONSES, ids=ids(SUMMONSES))
def test_every_fixture_summons_gives_its_number(fixture):
    assert (
        parse_summons(fixture_text(fixture["id"]).norm).doc_number
        == fixture["expected"]["doc_number"]
    )
