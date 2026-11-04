"""The premade trips on the landing page: real, public, read-only trips owned by a system account.

data.py     the trips (places and coordinates only)
build.py    turns them into Firestore documents, and the landing page's summary of them
seed.py     writes them (idempotently); scripts/seed_premade_trips.py is its command line
featured.py reads the summary back for GET /trips/featured
"""
