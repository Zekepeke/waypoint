"""Files shared in the assistant chat (Story 10): images, PDFs and .ics calendar files, checked by their real content
and capped at 10 MB (sniff.py), then read into text and items (title, date, time, place, price) the assistant can
answer from and propose adding to the itinerary (service.py). Only what's read is kept, in
trips/{tripId}/chatUploads/{id} (repository.py); the file itself isn't stored.
"""
