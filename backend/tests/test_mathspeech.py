from app.ai.mathspeech import display, speakable


def test_display():
    assert display(r"Solve $2x + 3 = 11$ now") == "Solve 2x + 3 = 11 now"
    assert display(r"$$\frac{2x}{2} = \frac{8}{2}$$").strip() == "2x/2 = 8/2"
    assert display(r"$x^2 + \sqrt{9}$") == "x² + √9"
    assert display(r"Area $A = \pi r^2$") == "Area A = π r²"
    assert display("It costs $5 and $10.") == "It costs $5 and $10."


def test_speakable_fractions():
    assert speakable("2/3") == "2 out of 3"
    assert speakable(r"$\frac{2}{3}$ of the class") == "2 out of 3 of the class"
    assert speakable("x/2") == "x over 2"
    assert speakable("So x = 8/2.") == "So x equals 8 out of 2."  # end of a sentence
    assert speakable("Take 8/2.5 of it") == "Take 8 over 2.5 of it"  # a decimal is not a whole-number fraction
    assert speakable("Divide: 2x/2 = 8/2") == "Divide: 2 x over 2 equals 8 out of 2"


def test_speakable_operators_and_powers():
    assert speakable("2x + 3 = 11") == "2 x plus 3 equals 11"
    assert speakable("3x - 4 = 11") == "3 x minus 4 equals 11"
    assert speakable("x² + y³") == "x squared plus y cubed"
    assert speakable("$x^4$") == "x to the power of 4"
    assert speakable("√16 = 4") == "the square root of 16 equals 4"
    assert speakable("5 × 3 ÷ 2") == "5 times 3 divided by 2"
    assert speakable("The temperature fell to -5 degrees") == "The temperature fell to negative 5 degrees"


def test_speakable_units_and_words():
    assert speakable("72 km/h = 20 m/s") == "72 kilometres per hour equals 20 metres per second"
    assert speakable("Water boils at 100 °C") == "Water boils at 100 degrees Celsius"
    assert speakable("an area of 5 cm²") == "an area of 5 square centimetres"
    assert speakable("H₂O and CO₂") == "H 2 O and CO 2"
    assert speakable("50%") == "50 percent"
    # Ordinary words with hyphens and slashes in prose stay readable.
    assert speakable("a well-known and/or long-term plan") == "a well-known and/or long-term plan"
    assert speakable("It takes 3-4 weeks") == "It takes 3-4 weeks"
