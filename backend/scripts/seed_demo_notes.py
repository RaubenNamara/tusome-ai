"""Add (or remove) published demo notes for trying the reader.

    .venv\\Scripts\\python scripts\\seed_demo_notes.py <owner_username>
    .venv\\Scripts\\python scripts\\seed_demo_notes.py <owner_username> --remove

Notes are owned by the given teacher/admin and published. Every demo note
title starts with "Demo:" so they are easy to spot and remove.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from app.db import create_tables, new_session  # noqa: E402
from app.models import Document, User  # noqa: E402

NOTES = [
    ("Demo: Latitude and the Equator", "Geography", "S.1", [
        "Lines of latitude are imaginary lines drawn on a map or globe from east to west. They are used together with lines of longitude to give the exact position of any place on the Earth's surface.",
        "The most important line of latitude is the Equator, which is marked as 0 degrees. It divides the Earth into two equal halves: the Northern Hemisphere and the Southern Hemisphere. The Equator passes through Uganda, crossing the country near Entebbe and Kayabwe, where a monument marks the line.",
        "Places close to the Equator receive the sun's rays almost directly overhead all year round. For this reason they are hot, and day and night are about twelve hours long throughout the year. As you move away from the Equator towards the poles, temperatures generally fall.",
        "Lines of longitude run from the North Pole to the South Pole. The Prime Meridian, marked 0 degrees, passes through Greenwich in England and divides the Earth into the Eastern and Western Hemispheres. Uganda lies east of the Prime Meridian, so it is in the Eastern Hemisphere.",
    ]),
    ("Demo: Speed, Distance and Time", "Physics", "S.1", [
        "Speed is the distance moved by a body per unit time. It tells us how fast something is moving. The SI unit of speed is metres per second (m/s), although kilometres per hour (km/h) is often used for vehicles.",
        "Speed is calculated using the formula: speed = distance divided by time. For example, a boda boda that travels 30 km in half an hour has an average speed of 30 divided by 0.5, which is 60 km/h.",
        "Average speed is the total distance travelled divided by the total time taken. A taxi from Kampala to Jinja may stop and start many times, so its speed changes, but its average speed for the whole journey can still be found.",
        "Velocity is speed in a stated direction. Two cars moving at 50 km/h have the same speed, but if one moves north and the other moves south, their velocities are different. Speed is a scalar quantity, while velocity is a vector quantity.",
        "To convert km/h to m/s, multiply by 1000 and divide by 3600. For instance, 72 km/h is the same as 20 m/s.",
    ]),
    ("Demo: Acids, Bases and Indicators", "Chemistry", "S.2", [
        "An acid is a substance that produces hydrogen ions when dissolved in water. Acids taste sour, turn blue litmus paper red and have a pH below 7. Common examples are the citric acid in lemons and the hydrochloric acid in our stomachs.",
        "A base is a substance that reacts with an acid to form a salt and water only. Bases that dissolve in water are called alkalis. Alkalis feel soapy, turn red litmus paper blue and have a pH above 7. Wood ash in water and sodium hydroxide are examples.",
        "The pH scale runs from 0 to 14. A pH of 7 is neutral, like pure water. The lower the pH, the stronger the acid; the higher the pH, the stronger the alkali.",
        "When an acid reacts with a base, the reaction is called neutralisation. Farmers use this idea when they add lime to acidic soil, and people take antacid tablets to neutralise excess stomach acid during indigestion.",
        "Indicators are substances that change colour depending on whether a solution is acidic or alkaline. Litmus, phenolphthalein and methyl orange are laboratory indicators. A simple indicator can also be made at home by boiling red cabbage or hibiscus flowers in water.",
    ]),
    ("Demo: Simultaneous Equations", "Mathematics", "S.2", [
        "Simultaneous equations are two or more equations with the same unknowns that are true at the same time. To solve them means to find the values of the unknowns that satisfy all the equations together.",
        "In the elimination method, the equations are added or subtracted so that one unknown disappears. For example, in x + y = 10 and x - y = 4, adding the two equations gives 2x = 14, so x = 7. Putting x = 7 into the first equation gives y = 3.",
        "In the substitution method, one equation is rearranged to make one unknown the subject, and that expression is substituted into the other equation. From y = 2x and x + y = 9, substituting gives x + 2x = 9, so 3x = 9 and x = 3, then y = 6.",
        "Always check the answer by putting the values back into both original equations. If both equations are true, the solution is correct.",
        "Simultaneous equations solve everyday problems. If 2 pens and 1 book cost 3,000 shillings, and 1 pen and 1 book cost 2,200 shillings, subtracting the second from the first shows that one pen costs 800 shillings, so the book costs 1,400 shillings.",
    ]),
    ("Demo: The Road to Uganda's Independence", "History", "S.3", [
        "Uganda was a British protectorate from 1894. During the colonial period, Africans had little say in how the country was governed, and many people began to demand self-rule.",
        "After the Second World War, political awareness grew across Africa. Ugandan political parties were formed, among them the Uganda National Congress in 1952, the Democratic Party in 1954 and the Uganda People's Congress in 1960.",
        "Elections were held in 1961 and again in 1962. After the 1962 elections, Milton Obote became the Prime Minister, leading a coalition of the Uganda People's Congress and Kabaka Yekka.",
        "Uganda gained independence from Britain on 9th October 1962. The Uganda flag of black, yellow and red was raised at Kololo, and the date is celebrated every year as Independence Day.",
    ]),
    ("Demo: Parts of Speech", "English", "S.1", [
        "Every word in an English sentence belongs to a word class, also called a part of speech. Knowing the parts of speech helps us build correct sentences and understand grammar rules.",
        "A noun names a person, place, thing or idea, such as teacher, Gulu, book or happiness. A pronoun takes the place of a noun, for example he, she, it and they.",
        "A verb shows an action or a state, such as run, write or is. An adjective describes a noun: in 'the tall girl', the word tall is an adjective.",
        "An adverb describes a verb, an adjective or another adverb, and it often ends in -ly. In 'The girl ran quickly', quickly is an adverb because it tells us how she ran.",
        "Other parts of speech include prepositions such as on, under and between, conjunctions such as and, but and because, and interjections such as Oh! and Wow!",
    ]),
    ("Demo: Soil and Its Types", "Agriculture", "S.1", [
        "Soil is the thin top layer of the Earth's surface in which plants grow. It is made up of mineral particles, humus, water, air and living organisms such as earthworms and bacteria.",
        "Sandy soil has large particles with big spaces between them. Water drains through it quickly, so it dries out fast and holds few nutrients. Clay soil has very fine particles; it holds a lot of water but drains poorly and becomes hard when dry.",
        "Loam soil is a mixture of sand, silt and clay together with plenty of humus. It holds enough water while still draining well, and it is rich in nutrients. For this reason loam is the best soil for growing most crops, such as maize, beans and bananas.",
        "Farmers can improve soil fertility by adding manure or compost, by rotating crops and by mulching, which keeps moisture in the soil and adds humus as the mulch rots.",
    ]),
]


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    create_tables()
    with new_session() as db:
        owner = db.scalar(select(User).where(func.lower(User.username) == sys.argv[1].lower()))
        if owner is None:
            print(f"No user {sys.argv[1]}")
            return 1
        existing = db.scalars(
            select(Document).where(Document.owner_id == owner.id, Document.title.like("Demo:%"))
        ).all()
        if "--remove" in sys.argv:
            for d in existing:
                db.delete(d)
            db.commit()
            print(f"Removed {len(existing)} demo notes")
            return 0
        have = {d.title for d in existing}
        added = 0
        for title, subject, level, paras in NOTES:
            if title in have:
                continue
            db.add(Document(
                owner_id=owner.id, title=title, subject=subject, class_level=level, source="text",
                paragraphs=[{"page": 1, "text": p} for p in paras], published=True,
            ))
            added += 1
        db.commit()
        print(f"Added {added} demo notes (published, owner {owner.username})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
