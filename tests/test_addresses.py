from app.services.addresses import checksummed, parse_address, short

CHECKSUMMED = "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"  # the EIP-55 specification's example


def test_accepts_lowercase_uppercase_and_correctly_checksummed_addresses():
    assert parse_address(CHECKSUMMED) == CHECKSUMMED.lower()
    assert parse_address(CHECKSUMMED.lower()) == CHECKSUMMED.lower()
    assert parse_address("0x" + CHECKSUMMED[2:].upper()) == CHECKSUMMED.lower()
    assert parse_address(f"  {CHECKSUMMED}  ") == CHECKSUMMED.lower()


def test_rejects_a_typo_in_a_checksummed_address():
    typo = CHECKSUMMED.replace("5aAe", "5AAe")  # one letter's case changed
    assert parse_address(typo) is None


def test_rejects_things_that_are_not_addresses():
    for text in ("", "hello", "0x1234", CHECKSUMMED[:-1], CHECKSUMMED + "0", "0x" + "g" * 40):
        assert parse_address(text) is None
    assert parse_address("0x" + "0" * 40) is None  # the burn address would flood the bot


def test_checksum_and_short_form():
    assert checksummed(CHECKSUMMED.lower()) == CHECKSUMMED
    assert short(CHECKSUMMED) == "0x5aAe…eAed"
