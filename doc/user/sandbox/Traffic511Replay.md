# Bay Area regional replay, November 24, 2026

## Regional transit

The OTP graph used the complete active regional GTFS with feed ID `RG`, the November 24 service day,
and an Oakland/Emeryville OSM extract. The timetable included 41 agencies and 665 routes. The street
extract limits door-to-door walking coverage. The transit comparison below used stop IDs as
endpoints. All times are Pacific.

At 08:56:10 the regional feed contained 4,013 TripUpdates. All 4,013 trip IDs matched trips active
in the regional timetable. With default stop matching OTP applied 3,835 updates (95.56%).
With `reconcileStopSequence` enabled it applied 3,991 (99.45%). Confirming one-based positions
against explicit stop IDs recovered 129 updates and ordering uniquely identified stops
recovered another 27. The remaining 22 contained invalid stop sequences or negative inter-stop
running times. These counts measure how many agency updates OTP can apply. Prediction accuracy
requires observed arrivals.

The check also corrects some updates that previously passed validation. For trip
`RG:SF:12134352_M21`, the agency paired sequence 8 with stop `16993` and a time of 08:55:52.
In the static timetable, the eighth stop is `16993`, scheduled at 08:56:03. Its GTFS sequence
number is different. Looking up GTFS sequence 8 directly would attach that prediction to stop
`16991`, scheduled at 08:51:00.

| Request                                                                                                                         | Static RG                                                                                                               | Same graph with RG TripUpdates                                                                                                                                                     |
| ------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| AC Transit J, trip `RG:AC:557020`, stop `RG:50528` in Emeryville to `RG:50019` at Salesforce Transit Center, depart after 08:58 | 09:01:00 to 09:27:00                                                                                                    | 09:01:00 to 09:20:56. The selected bus and geometry were the same.                                                                                                                 |
| AC Transit 57, trip `RG:AC:8099020`, stop `RG:58617` at Christie Avenue and Powell Street Plaza                                 | 09:12:55 arrival                                                                                                        | 09:14:50 predicted arrival, 115 seconds later.                                                                                                                                     |
| From `RG:53836` (14th Avenue and East 21st Street) to `RG:51828` (11th and Clay), depart after 09:11:20                         | Route 96 `RG:AC:469020` to 12th and Oak at 09:30:24. Board route 40 `RG:AC:4462020` at 09:32:42 and arrive at 09:37:00. | Route 96 is predicted to depart the origin at 09:28:54. Stay on board to 12th and Harrison at 09:42:29, then take the later 40 `RG:AC:8153020` at 09:52:52 and arrive at 09:56:42. |

The third request changed both the transfer stop and the connecting bus. At 12th and Oak the
scheduled connection had 2 minutes 18 seconds of transfer time. The agency predicted a 09:41:33
arrival for the 96 and a 09:30:58 departure for the original 40, a missed connection of 10 minutes
35 seconds. The revised itinerary arrived 19 minutes 42 seconds later. To replay it, use its stop
IDs, set the time to `09:11:20`, and replace the bus mode with `TRANSIT`.

To repeat the first request against a saved capture, send this query to `/otp/gtfs/v1` with the RG
updaters enabled, then against the same graph with those updaters removed.

```graphql
{
  plan(
    fromPlace: "RG:50528"
    toPlace: "RG:50019"
    date: "2026-11-24"
    time: "08:58:00"
    transportModes: [{ mode: BUS }, { mode: WALK }]
  ) {
    itineraries {
      legs {
        mode
        trip {
          gtfsId
        }
        startTime
        endTime
        realTime
        legGeometry {
          points
        }
      }
    }
  }
}
```

A separate regional-only capture at 09:16:07 returned the static archive, 4,031 TripUpdates, 115
ServiceAlerts and 1,986 VehiclePositions. OTP applied 4,006 TripUpdates (99.38%). One BART
added trip supplied a blank route ID and only one stop. OTP rejected that trip and processed the
rest of the batch. The GraphQL API returned all 115 alerts. OTP applied
1,548 vehicle positions. Of the remainder, 424 lacked a trip descriptor and 14 referenced trips
absent from the matching regional timetable. The capture tool strips credential-bearing ZIP
metadata while preserving GTFS table contents.

An outage replay on the running server advanced the refresh clock to the 30-minute expiry.
Route 57 at stop `RG:58617` went from a 115-second agency delay to the scheduled arrival.
After a simulated fresh publication the same stop again showed the 115-second delay. The test
polled local files every two seconds and made no upstream requests.

## Street closure

A synthetic WZDx report closed the vehicle carriageway on OSM way `22374856`, Horton Street in
Emeryville, from 08:20 to 09:00. The graph used real OSM geometry and three AC Transit routes from
the RG feed. Each run used the same captured regional transit updates. The origin was
`37.82970, -122.28770` and the destination was `37.83240, -122.28856`.

| Request                     | Baseline                   | Closure replay                                                |
| --------------------------- | -------------------------- | ------------------------------------------------------------- |
| Drive at 08:15              | 28 s via Horton            | 28 s via Horton                                               |
| Drive at 08:30              | Arrive 08:30:28 via Horton | Arrive 08:31:17 via Horton, Park, Hubbard, Sherwin and Horton |
| Drive to arrive at 08:30    | Depart 08:29:32            | Depart 08:28:43 via the same detour                           |
| Drive at 09:10              | 28 s via Horton            | 28 s via Horton                                               |
| Walk or wheelchair at 08:30 | 230 s                      | 230 s                                                         |
| Cycle at 08:30              | 63 s                       | 63 s                                                          |

The actual 08:56 regional road capture produced the baseline Horton itinerary. The 49-second detour
measures the effect of the synthetic report.

## Local routing performance

OTP's SpeedTest ran five transit requests on the complete November 24 RG timetable and the
Oakland/Emeryville street extract, using graph serialization version 293. Four requests used
the stop pairs in the regional transit table above. They comprised the J at 08:58, the 57 at
09:09 from `RG:51163`, and the 96/40 both departing at 09:11:20 and arriving by 09:58.
The fifth request started on Horton Street at `37.83240, -122.28856` at 08:58 and reached
`RG:50019` by walking to the F bus. Times are Pacific.

Both configurations used scheduled transit. One had no road updater and the other loaded the
08:56 traffic capture. All five cases returned transit journeys. The 12 selected itineraries
had identical output CSVs, including their routes, stops, times and costs.

| Median of five-request sample means | Scheduled RG | Scheduled RG with captured road traffic |
| --- | ---: | ---: |
| End-to-end routing | 28 ms | 25 ms |
| RAPTOR worker | 8.5 ms | 8 ms |

Each configuration ran in three fresh Java 25 processes with four processors available and a
4 GB maximum heap. Each process used SpeedTest options `-p md -n 4 -i 3 -0`. Timings use the
last two samples per process, after warm-up and replay initialization. The end-to-end sample
means ranged from 21–34 ms for the schedule and 24–28 ms with road traffic. The overlapping
ranges and small local workload limit performance conclusions. The repository's CI benchmark
uses larger, fixed datasets. [OTP performance benchmark](https://github.com/opentripplanner/OpenTripPlanner/blob/f95a1b72bf/test/performance/README.md)

## Oakland I-580 west to I-80 east

The Oakland graph includes the fork on westbound I-580 at OSM node `99569399`.
Its Berkeley branch, way `123867375`, carries the destination reference `I 580 West;I 80 East`.
The other branch, way `119058993`, leads toward San Francisco. A synthetic WZDx fixture
closes part of the Berkeley branch from November 24 at 23:00 to November 25 at 05:30.
The fixture uses November 2026 dates and the overnight hours from the April 2023 Caltrans
announcement. Geometry © OpenStreetMap contributors. [OSM way](https://www.openstreetmap.org/way/123867375) · [Caltrans closure notice](https://dot.ca.gov/caltrans-near-me/district-4/d4-news/2023-04-26-wb580-eb80-interchange-closure)

The test fixture is `application/src/ext-test/resources/org/opentripplanner/ext/traffic511/oakland-ramp-wzdx.json`.

OTP's car street search from the fork to OSM node `30362587` on eastbound I-80 took
57 seconds on the baseline graph. The replay found the same 57-second trip at 22:30
and at 05:35, in both search directions. At 00:15 the closure removed the through trip.
Of the graph's 2,281 edges, only the Berkeley branch matched the closure. Splitting the
branch downstream of the work at `37.8268160, -122.2888810` left the remaining section
open for a driver starting there. At 05:30 exactly, a car could depart the fork for I-80.
An arrive-by trip at the same instant would have needed to use the ramp before it reopened.

The available extract yielded no alternate through route from the fork during the closure.
Caltrans' temporary detour directed traffic through the toll-plaza parking lot under
officer and sign control. Reproducing that detour requires a verified, legally traversable
connection for its operating hours.

## Richmond–San Rafael shared-use path

Two WZDx features in the 08:56 capture named the Richmond–San Rafael Bridge in their
cross-street fields. They reported partial or unknown vehicle impact on I-580 and supplied
no lane or shared-use path identifier. WZDx 4.1 defines sidewalk and bike-lane types, and RG
provides transit service and alerts. A confirmed closure of the bridge's shared-use path
requires separate facility evidence. The published bridge guide links closure notices and
transit options. [511 bridge guide](https://511.org/travel/biking-walking/access/bridges) · [WZDx 4.1 lane types](https://raw.githubusercontent.com/usdot-jpo-ode/wzdx/main/schemas/4.1/RoadEventFeature.json)

## December 1 follow-up

### Reproduce the GraphQL A/B test

From the repository root, run the following with the shaded JAR built from this branch.
The test starts a local server, loads a saved graph and queries both `/otp/gtfs/v1` and
`/otp/transmodel/v3`. It checks source filtering, the GeoJSON returned with each source ID,
and detour attribution for a direct drive and a transit transfer. The fixture contains
synthetic closures, a reported delay and a December 1 PeMS measurement. It runs entirely
from local files.

```shell
uv run script/traffic-511/test_graphql_replay.py otp-shaded/target/otp-shaded-2.11.0-511-SNAPSHOT.jar
```

| Request (Pacific) | `ignoreStreetTraffic: true` | Traffic enabled |
| --- | --- | --- |
| Horton Street, depart or arrive at 08:30 | 28 s | 77 s via Hubbard Street. Both arms return to 28 s after reopening. |
| Transfer from train to bus, depart at 08:15 or arrive by 08:59 | Walk 85 s on Station Walk and board the 08:34 bus | Walk 480 s on Outer Walk and board the 08:42 bus. The 09:30 transfer uses Station Walk again. |
| Westbound I-580 at Peralta Street, depart at 08:55 | 7 s, generalized cost 15, empty notices | 17 s, generalized cost 36, same geometry. The leg carries `MEASURED_SPEED` with source ID `417234`. At 09:05 the reading has expired. |

Caltrans station 417234 reported 25.1 mph at 08:30 with 60% observed data. Of the
3,905 District 4 station records, 1,251 mainline stations had a positive speed, positive
sample count and at least 50% observed data. On the previously reviewed eastbound I-80
route F section, station 401892 reported 0% observed. Both arms returned 14 s there.
These checks establish when a measurement changes a trip. Scoring the car travel-time
error still requires independently observed crossings of the same gates during the forecast.
[Caltrans PeMS downloads](https://pems.dot.ca.gov/)

The two small OSM extracts in `script/traffic-511/test-data` contain road geometry
© OpenStreetMap contributors, available under the ODbL. The Horton fixture uses roads
from the November 24 Oakland extract. The Peralta fixture uses roads around OSM way
`28411014` from the December 1 map download. The adjacent PeMS station rows come from
the public station directory and District 4 five-minute feed captured at 08:43:47 Pacific.
The station layout and timetable were constructed for this test.
[OpenStreetMap attribution and license](https://www.openstreetmap.org/copyright)

### Signed Oakland detour and Richmond–San Rafael crossing

Expanding the Oakland graph west to the toll plaza exposed the parking-lot entrance,
circulation roads and eastbound return ramp. A car street search anchored to OSM vertices
`99569399` and `30362587` returned **57 s over 1,392 m** with traffic ignored. With the
existing overnight closure fixture active at 00:15, it returned **249 s over 4,952 m**
in both search directions. The path took the parking-lot exit (way `264089190`), followed
the one-way circulation aisles and rejoined eastbound I-80 on way `32661312`. This matches
the published detour movement. Starting at a latitude and longitude at the fork also
allowed OTP to start on a nearby surface street, so the freeway check used exact vertices.
[Caltrans signed detour](https://dot.ca.gov/caltrans-near-me/district-4/d4-news/2023-04-26-wb580-eb80-interchange-closure)

The December 1 WZDx capture contained 322 features. The report naming the Richmond–San
Rafael Bridge described eastbound right-shoulder work. MTC separately lists the shared-use
path as closed on Tuesday morning and open on Friday morning. Between the ends of OSM
way `746840097`, OTP offered a 1,299 s bike crossing and a 4,811 s walking or wheelchair
crossing at 09:00 on **both** days, with either value of the switch. **The Tuesday trips
conflict with the published operating hours.** A consumer cannot infer availability of
this path from that shoulder report. Bridge acceptance requires routing against the
facility's operating calendar, including holidays, and testing the applicable transit
alternatives during closures.
[MTC path hours, holiday exceptions and shuttle schedule](https://mtc.ca.gov/operations/programs-projects/bridges/richmond-san-rafael-bridge/richmond-san-rafael-bridge-path)

### Observed bus arrivals

The November regional stop-observations archive supplied outcomes for the 08:56:10
November 24 forecast. We selected all scheduled arrivals in the next 30 minutes on AC
Transit routes 40, 57, 96, F and J. We matched the service day, trip, stop sequence,
arrival stop and scheduled arrival. The scorer excluded 31 removed or non-scheduled
trip/stops and 32 already-arrived or high-uncertainty outcomes.

| Forecast | Arrivals | Median absolute error | 90th percentile |
| --- | ---: | ---: | ---: |
| Schedule | 748 | 98 s | 302 s |
| Agency prediction when available, otherwise schedule | 748 | 65 s | 249 s |

The retained arrivals covered 44 trips, with explicit predictions for 733 arrivals.
These are stop-level errors from one morning. The archive can derive outcomes from
final agency predictions or vehicle positions. This comparison had zero trips eligible for
a trained road-delay estimate. Seven new December 1 captures paired AC Transit TripUpdates
and VehiclePositions with PeMS between 08:54 and 09:01 Pacific. They cover two distinct
five-minute PeMS intervals on one date. The road-delay experiment still needs qualifying
detector history from five earlier comparable dates and separate training and holdout trips.
[511 regional feeds](https://511.org/open-data/transit) · [511 historical archives](https://511.org/open-data/faqs)

### Full Helsinki SpeedTest

The repository's 408-case Helsinki workload ran on Java 25 with six processors, the fixed
February 19 GTFS and OSM inputs, no road updater, and SpeedTest options
`-p md -n 4 -i 3 -0`. Each revision built its own graph. Times below are the means of
the last three sample means.

| Build | End-to-end | RAPTOR worker | Cases matching repository expectations |
| --- | ---: | ---: | ---: |
| Pre-traffic control `415f885e93` | 121.0 ms | 62.7 ms | 186 / 408 |
| Traffic branch with the GraphQL switch | 120.3 ms | 62.0 ms | 170 / 408 |

A second independent graph build of the same traffic revision matched 187 / 408.
Its output differed from the first traffic build in 114 cases, compared with 108 cases
that differed between the first traffic build and the control. The similar timings
showed no clear slowdown in this run. The golden-result check remains failing and
the independent builds do not isolate a traffic-specific cause. This workload measures
the default routing path. Load with an active regional traffic snapshot remains a
separate deployment question.
[OTP performance workload](https://github.com/actransitorg/OpenTripPlanner/blob/traffic-511/test/performance/README.md)

[Operator and replay instructions](Traffic511.md)
