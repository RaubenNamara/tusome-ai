from app.ai.command_words import instruction_for


def test_command_words():
    assert "STATE" in instruction_for("State two uses of water.")
    assert "STATE" in instruction_for("Name the organ that pumps blood.")
    assert "STATE" in instruction_for("1. List three types of soil")
    assert "DEFINITION" in instruction_for("Define photosynthesis.")
    assert "DEFINITION" in instruction_for("What is meant by a limiting factor?")
    assert "EXPLAIN" in instruction_for("Explain why loam soil is good for crops.")
    assert "EXPLAIN" in instruction_for("Why do leaves look green?")
    assert "CALCULATE" in instruction_for("Calculate the speed of a car that travels 120 km in 2 hours.")
    assert "CALCULATE" in instruction_for("Solve 2x + 3 = 11")
    assert "CALCULATE" in instruction_for("How many moles are in 36 g of water?")
    assert "COMPARE" in instruction_for("Distinguish between weathering and erosion.")
    assert "COMPARE" in instruction_for("What is the difference between speed and velocity?")
    assert "COMPARE" in instruction_for("What are the differences between plant and animal cells?")
    assert "DESCRIBE" in instruction_for("Describe the structure of the heart.")
    assert "DISCUSS" in instruction_for("Discuss the effects of deforestation in Uganda.")
    assert "direct" in instruction_for("What is the capital of Uganda?")
    # The command word of the actual question, after some context.
    assert "STATE" in instruction_for("Water is important to living things. State two of its uses.")
    assert instruction_for("hello there") is None
    # Follow-ups asking for the answers to earlier questions.
    for q in ("now provide answers of the above qn", "give me the answers", "Answer the above questions",
              "please solve them", "Show the working", "answers to the above questions please"):
        assert "EVERY question" in instruction_for(q), q
    assert "STATE" in instruction_for("Give two uses of water.")
