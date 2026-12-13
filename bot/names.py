"""Random names shown instead of real ones until the reveal: stars, constellations and moons."""
import random

NAMES = (
    # stars
    "Achernar", "Acrux", "Adhara", "Albireo", "Alcor", "Aldebaran", "Algol", "Alnilam", "Alphard", "Altair",
    "Antares", "Arcturus", "Bellatrix", "Betelgeuse", "Canopus", "Capella", "Castor", "Deneb", "Denebola",
    "Diphda", "Electra", "Enif", "Fomalhaut", "Hadar", "Izar", "Kochab", "Markab", "Merak", "Mimosa",
    "Mintaka", "Mira", "Mizar", "Nunki", "Polaris", "Pollux", "Procyon", "Regulus", "Rigel", "Sadr", "Saiph",
    "Shaula", "Sirius", "Spica", "Suhail", "Thuban", "Vega", "Wezen", "Zaurak",
    # constellations
    "Andromeda", "Aquila", "Auriga", "Carina", "Cassiopeia", "Centaurus", "Cepheus", "Columba", "Corvus",
    "Cygnus", "Draco", "Hydra", "Lyra", "Orion", "Pegasus", "Perseus", "Phoenix", "Pyxis", "Vela", "Volans",
    # moons and small worlds
    "Ariel", "Callisto", "Charon", "Deimos", "Dione", "Enceladus", "Europa", "Ganymede", "Hyperion",
    "Iapetus", "Io", "Miranda", "Oberon", "Phobos", "Rhea", "Tethys", "Titan", "Titania", "Triton", "Umbriel",
    "Ceres", "Vesta", "Pallas", "Eris", "Sedna", "Haumea", "Quaoar", "Halley",
)

_rng = random.SystemRandom()


def pick_two() -> tuple[str, str]:
    a, b = _rng.sample(NAMES, 2)
    return a, b
