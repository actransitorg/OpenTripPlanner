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
             $time: PlanDateTimeInput!, $modes: PlanModesInput!, $ignore: Boolean,
             $sources: [StreetTrafficSource!], $details: Boolean! = false) {
  planConnection(origin: $from, destination: $to, dateTime: $time, modes: $modes,
                 preferences: { street: { ignoreStreetTraffic: $ignore, streetTrafficSources: $sources } }) {
    routingErrors { code }
    edges { node { duration generalizedCost
      detours: avoidedStreetTrafficNotices @include(if: $details) { ...Report }
      legs {
      mode duration trip { gtfsId } legGeometry { points } steps { streetName }
      streetTrafficNotices { basis sourceId ...Report @include(if: $details) }
    } } }
  }
}
fragment Report on StreetTrafficNotice { source sourceId geometry closureGeometry }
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
    closure = json.loads((replay / "work-zones.json").read_text())["features"][0]["geometry"]
    event = {
        "id": "horton-delay", "status": "ACTIVE", "headline": "Northbound delay",
        "geography": {"type": "Polygon", "coordinates": [[
            [-122.289, 37.830], [-122.287, 37.830], [-122.287, 37.833], [-122.289, 37.830],
        ]]},
        "+closure_geography": closure,
        "roads": [{"name": "Horton Street", "direction": "Northbound", "+road_advisory": "5 minutes delay"}],
        "schedule": {"intervals": ["2026-12-01T18:00Z/2026-12-01T18:30Z"]},
    }
    duplicate_closure = {
        **event, "id": "second-horton-closure",
        "roads": [{"name": "Horton Street", "direction": "Northbound", "state": "closed"}],
        "schedule": {"intervals": ["2026-12-01T16:38Z/2026-12-01T16:42Z"]},
    }
    write_json(replay / "events.json", {"events": [event, duplicate_closure]})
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
    def plan(self, origin, destination, clock, modes, ignore, arrive_by=False, **options):
        time_field = "latestArrival" if arrive_by else "earliestDeparture"
        variables = {
            "from": origin,
            "to": destination,
            "modes": modes,
            "time": {time_field: f"2026-12-01T{clock}:00-08:00"},
        }
        variables.update(options)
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
        details = self.plan(
            coord(37.827486, -122.28146), coord(37.82751, -122.283604), "08:55",
            {"directOnly": True, "direct": ["CAR"]}, False, sources=["PEMS"], details=True,
        )
        self.assertEqual([], details["detours"])
        station = details["legs"][0]["streetTrafficNotices"][0]
        self.assertEqual("417234", station["sourceId"])
        self.assertEqual("Point", station["geometry"]["type"])
        longitude, latitude = station["geometry"]["coordinates"]
        self.assertLess(longitude, -122)
        self.assertGreater(latitude, 37)

    def test_optional_detour_evidence_and_source_selection(self):
        for arrive_by in (False, True):
            def drive(sources, ignore=False, details=True):
                return self.plan(
                    coord(37.82970, -122.28770), coord(37.83240, -122.28856),
                    "08:30", {"directOnly": True, "direct": ["CAR"]}, ignore, arrive_by,
                    sources=sources, details=details,
                )

            report = drive(["WORK_ZONES"])["detours"]
            self.assertEqual(["horton-test"], [n["sourceId"] for n in report])
            self.assertEqual("511 WZDx", report[0]["source"])
            fixture = json.loads((FIXTURES / "work-zones.json").read_text())
            expected = fixture["features"][0]["geometry"]
            self.assertEqual(expected["type"], report[0]["geometry"]["type"])
            self.assertEqual(
                [[round(v, 6) for v in point] for point in expected["coordinates"]],
                report[0]["geometry"]["coordinates"],
            )
            self.assertIsNone(report[0]["closureGeometry"])
            for sources, ignore in (([], False), (["EVENTS", "PEMS"], False), (["WORK_ZONES"], True)):
                result = drive(sources, ignore)
                self.assertEqual((28, []), (result["duration"], result["detours"]))
            self.assertNotIn("detours", drive(None, details=False))

    def test_transmodel_source_filter_and_geometry(self):
        query = """
        query Example($sources: [StreetTrafficSource!]) {
          trip(from: {coordinates: {latitude: 37.82970, longitude: -122.28770}},
               to: {coordinates: {latitude: 37.83240, longitude: -122.28856}},
               dateTime: "2026-12-01T08:30:00-08:00", modes: {directMode: car, transportModes: []},
               streetTrafficSources: $sources) {
            tripPatterns { duration avoidedStreetTrafficNotices { sourceId geometry } }
          }
        }
        """
        url = self.endpoint.replace("/gtfs/v1", "/transmodel/v3")
        def pattern(sources):
            return fetch(url, query, {"sources": sources})["trip"]["tripPatterns"][0]
        self.assertEqual([], pattern([])["avoidedStreetTrafficNotices"])
        notices = pattern(["WORK_ZONES"])["avoidedStreetTrafficNotices"]
        self.assertEqual("horton-test", notices[0]["sourceId"])
        self.assertEqual("LineString", notices[0]["geometry"]["type"])

    def test_delay_detour_returns_source_area_and_affected_section(self):
        node = self.plan(
            coord(37.82970, -122.28770), coord(37.83240, -122.28856), "10:15",
            {"directOnly": True, "direct": ["CAR"]}, False, sources=["EVENTS"], details=True,
        )
        self.assertEqual(["horton-delay"], [n["sourceId"] for n in node["detours"]])
        notice = node["detours"][0]
        self.assertEqual("Polygon", notice["geometry"]["type"])
        self.assertEqual("LineString", notice["closureGeometry"]["type"])

    def test_overlapping_closures_require_individual_evidence(self):
        def drive(sources):
            return self.plan(
                coord(37.82970, -122.28770), coord(37.83240, -122.28856), "08:40",
                {"directOnly": True, "direct": ["CAR"]}, False, sources=sources, details=True,
            )

        both = drive(["EVENTS", "WORK_ZONES"])
        self.assertEqual((77, []), (both["duration"], both["detours"]))
        self.assertEqual(["second-horton-closure"], [n["sourceId"] for n in drive(["EVENTS"])["detours"]])

    def test_transfer_detour(self):
        node = self.plan(stop("origin"), stop("destination"), "08:15",
                         {"transitOnly": True}, False, sources=["WORK_ZONES"], details=True)
        self.assertEqual(["station-test"], [report["sourceId"] for report in node["detours"]])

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
