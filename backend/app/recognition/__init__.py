"""Photo-based equipment recognition (#50): Roboflow hosted inference + an explicit label map.

The flow is suggest → confirm → save: this package never writes to a location. It turns one
uploaded photo into detections and mapped suggestions; the Locations sheet shows them and the
user decides what is added. Credentials stay in the backend process.
"""
