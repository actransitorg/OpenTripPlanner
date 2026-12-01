"""Build a small OTP router and test paired GraphQL requests against one replay snapshot."""

# /// script
# requires-python = ">=3.11"
# dependencies = ["osmium>=4,<5"]
# ///

import argparse
import json
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

import osmium

FIXTURES = Path(__file__).with_name("test-data")
PLAN = """
query Replay($from: PlanLabeledLocationInput!, $to: PlanLabeledLocationInput!,
             $time: PlanDateTimeInput!, $modes: PlanModesInput!, $ignore: Boolean) {
  planConnection(origin: $from, destination: $to, dateTime: $time, modes: $modes,
                 preferences: { street: { ignoreStreetTraffic: $ignore } }) {
    routingErrors { code }
    edges { node { duration generalizedCost legs {
      mode duration trip { gtfsId } legGeometry { points } steps { streetName }
      streetTrafficNotices { basis sourceId }
    } } }
  }
}
"""


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def prepare(directory):
    shutil.copy(FIXTURES / "horton.osm.pbf", directory)
    shutil.copy(FIXTURES / "macarthur.osm.pbf", directory)
    with osmium.SimpleWriter(str(directory / "station.osm.pbf")) as writer:
        for entity in osmium.FileProcessor(str(FIXTURES / "station.osm")):
            writer.add(entity)
    with zipfile.ZipFile(directory / "station.gtfs.zip", "w") as feed:
        for file in sorted((FIXTURES / "gtfs").glob("*.txt")):
            feed.write(file, arcname=file.name)
    replay = directory / "replay"
    replay.mkdir()
    shutil.copy(FIXTURES / "work-zones.json", replay)
    for name in ("speeds.txt", "stations.xml"):
        shutil.copy(FIXTURES / name, replay)
    write_json(replay / "events.json", {"events": []})
    (replay / "captured-at.txt").write_text("2026-12-01T16:43:47Z", encoding="utf-8")
    write_json(directory / "otp-config.json", {"otpFeatures": {"Traffic511": True}})
    write_json(
        directory / "router-config.json",
        {
            "updaters": [
                {
                    "type": "traffic-511-replay",
                    "directory": str(replay),
                    "includeSpeeds": True,
                }
            ]
        },
    )
    write_json(
        directory / "build-config.json",
        {
            "transitServiceStart": "2026-11-30",
            "transitServiceEnd": "2026-12-02",
            "transitFeeds": [
                {
                    "type": "gtfs",
                    "source": (directory / "station.gtfs.zip").as_uri(),
                    "feedId": "TEST",
                }
            ],
            "islandPruning": {
                "islandWithStopsMaxSize": 0,
                "islandWithoutStopsMaxSize": 0,
            },
        },
    )


def fetch(endpoint, query, variables):
    data = json.dumps({"query": query, "variables": variables}).encode()
    req = Request(endpoint, data=data, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=30) as response:
        result = json.load(response)
    if result.get("errors"):
        raise AssertionError(result["errors"])
    return result["data"]


@contextmanager
def router(jar, directory):
    prepare(directory)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    endpoint = f"http://127.0.0.1:{port}/otp/gtfs/v1"
    with (directory / "server.log").open("w", encoding="utf-8") as log:
        java = ["java", "-Xmx1g", "-XX:ActiveProcessorCount=2", "-jar", str(jar)]
        subprocess.run(
            [*java, "--build", "--save", str(directory)],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=90,
        )
        proc = subprocess.Popen(
            [
                *java,
                "--load",
                "--port",
                str(port),
                "--bindAddress",
                "127.0.0.1",
                str(directory),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline and proc.poll() is None:
                try:
                    if fetch(endpoint, "{ feeds { feedId } }", {})["feeds"]:
                        break
                except URLError:
                    pass
                time.sleep(0.25)
            else:
                raise RuntimeError(
                    (directory / "server.log").read_text(errors="replace")[-4000:]
                )
            yield endpoint
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def coord(lat, lon):
    return {"location": {"coordinate": {"latitude": lat, "longitude": lon}}}


def stop(stop_id):
    return {"location": {"stopLocation": {"stopLocationId": "TEST:" + stop_id}}}


class TrafficReplayTest(unittest.TestCase):
    def plan(self, origin, destination, clock, modes, ignore, arrive_by=False):
        time_field = "latestArrival" if arrive_by else "earliestDeparture"
        variables = {
            "from": origin,
            "to": destination,
            "modes": modes,
            "time": {time_field: f"2026-12-01T{clock}:00-08:00"},
        }
        if ignore is not None:
            variables["ignore"] = ignore
        result = fetch(
            self.endpoint,
            PLAN,
            variables,
        )["planConnection"]
        self.assertTrue(result["edges"], result["routingErrors"])
        return result["edges"][0]["node"]

    def test_horton(self):
        def drive(clock, ignore, arrive_by=False):
            return self.plan(
                coord(37.82970, -122.28770),
                coord(37.83240, -122.28856),
                clock,
                {"directOnly": True, "direct": ["CAR"]},
                ignore,
                arrive_by,
            )

        for arrive_by in (False, True):
            with self.subTest(arrive_by=arrive_by):
                baseline = drive("08:30", True, arrive_by)
                replay = drive("08:30", False, arrive_by)
                self.assertEqual(28, baseline["duration"])
                self.assertEqual(77, replay["duration"])
                self.assertGreater(
                    replay["generalizedCost"], baseline["generalizedCost"]
                )
                self.assertNotEqual(
                    replay["legs"][0]["legGeometry"], baseline["legs"][0]["legGeometry"]
                )
                self.assertIn(
                    "Hubbard Street",
                    [s["streetName"] for s in replay["legs"][0]["steps"]],
                )
                self.assertEqual([], baseline["legs"][0]["streetTrafficNotices"])
                self.assertEqual(baseline, drive("09:10", False, arrive_by))

    def test_measured_freeway_speed(self):
        def drive(clock, ignore):
            return self.plan(
                coord(37.827486, -122.28146),
                coord(37.82751, -122.283604),
                clock,
                {"directOnly": True, "direct": ["CAR"]},
                ignore,
            )

        baseline = drive("08:55", True)
        measured = drive("08:55", False)
        self.assertEqual(measured, drive("08:55", None))
        self.assertEqual((7, 17), (baseline["duration"], measured["duration"]))
        self.assertGreater(measured["generalizedCost"], baseline["generalizedCost"])
        self.assertEqual(
            baseline["legs"][0]["legGeometry"], measured["legs"][0]["legGeometry"]
        )
        self.assertEqual([], baseline["legs"][0]["streetTrafficNotices"])
        self.assertEqual(
            [{"basis": "MEASURED_SPEED", "sourceId": "417234"}],
            measured["legs"][0]["streetTrafficNotices"],
        )
        self.assertEqual(baseline, drive("09:05", False))

    def test_station_transfer(self):
        def transfer(clock, ignore, arrive_by=False):
            node = self.plan(
                stop("origin"),
                stop("destination"),
                clock,
                {"transitOnly": True},
                ignore,
                arrive_by,
            )
            train, walk, bus = node["legs"]
            return (
                train["trip"]["gtfsId"],
                walk["steps"][0]["streetName"],
                walk["duration"],
                bus["trip"]["gtfsId"],
            )

        for clock, arrive_by in (("08:15", False), ("08:59", True)):
            with self.subTest(arrive_by=arrive_by):
                self.assertEqual(
                    ("TEST:rail", "Station Walk", 85, "TEST:early"),
                    transfer(clock, True, arrive_by),
                )
                self.assertEqual(
                    ("TEST:rail", "Outer Walk", 480, "TEST:late"),
                    transfer(clock, False, arrive_by),
                )
        self.assertEqual(
            ("TEST:reopened", "Station Walk", 85, "TEST:next"), transfer("09:15", False)
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar", type=Path)
    args = parser.parse_args()
    with (
        tempfile.TemporaryDirectory() as tmp,
        router(args.jar.resolve(), Path(tmp)) as url,
    ):
        TrafficReplayTest.endpoint = url
        result = unittest.TextTestRunner(verbosity=2).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(TrafficReplayTest)
        )
    raise SystemExit(0 if result.wasSuccessful() else 1)
