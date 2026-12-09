package org.opentripplanner.routing.service;

import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.function.Function;
import java.util.function.Supplier;
import org.jspecify.annotations.Nullable;
import org.opentripplanner.model.plan.Itinerary;
import org.opentripplanner.model.plan.Leg;
import org.opentripplanner.street.model.traffic.StreetTrafficNotice;
import org.opentripplanner.street.model.traffic.StreetTrafficSnapshot;

/** Counterfactual searches share a request and immutable traffic snapshot. The GraphQL field
 * triggers the comparison once, even when several itineraries or aliases request the result. */
final class TrafficDetours {

  private @Nullable Supplier<Map<Itinerary, List<StreetTrafficNotice>>> pendingComparison;
  private Map<Itinerary, List<StreetTrafficNotice>> reports = Map.of();

  private TrafficDetours(Supplier<Map<Itinerary, List<StreetTrafficNotice>>> comparison) {
    this.pendingComparison = comparison;
  }

  private synchronized List<StreetTrafficNotice> forItinerary(Itinerary itinerary) {
    if (pendingComparison != null) {
      reports = pendingComparison.get();
      pendingComparison = null;
    }
    return reports.getOrDefault(itinerary, List.of());
  }

  static void attach(
    List<Itinerary> planned,
    StreetTrafficSnapshot traffic,
    Function<StreetTrafficSnapshot, List<Itinerary>> route
  ) {
    var comparison = new TrafficDetours(() -> compare(planned, traffic, route));
    for (var itinerary : planned) {
      itinerary.setAvoidedStreetTrafficNotices(() -> comparison.forItinerary(itinerary));
    }
  }

  private record EventId(String source, String id) {
    static EventId of(StreetTrafficNotice notice) {
      return new EventId(notice.source(), notice.sourceId());
    }
  }

  private static Map<Itinerary, List<StreetTrafficNotice>> compare(
    List<Itinerary> planned,
    StreetTrafficSnapshot traffic,
    Function<StreetTrafficSnapshot, List<Itinerary>> route
  ) {
    var baseline = traffic.withoutEventEffects(notice -> true);
    if (baseline == traffic) {
      return Map.of();
    }
    var candidates = new LinkedHashSet<EventId>();
    for (var itinerary : route.apply(baseline)) {
      for (var leg : itinerary.legs()) {
        for (var notice : leg.streetTrafficNotices()) {
          if (isRoutingEvent(notice)) {
            candidates.add(EventId.of(notice));
          }
        }
      }
    }
    var evidence = new HashMap<Itinerary, LinkedHashSet<StreetTrafficNotice>>();
    for (var event : candidates) {
      var comparison = traffic.withoutEventEffects(n -> EventId.of(n).equals(event));
      if (comparison == traffic) {
        continue;
      }
      var alternatives = route.apply(comparison);
      for (var alternative : alternatives) {
        for (var leg : alternative.legs()) {
          var notices = leg
            .streetTrafficNotices()
            .stream()
            .filter(n -> isRoutingEvent(n) && EventId.of(n).equals(event))
            .toList();
          if (notices.isEmpty() || leg.legGeometry() == null) {
            continue;
          }
          var matches = planned
            .stream()
            .filter(itinerary ->
              itinerary
                .legs()
                .stream()
                .anyMatch(actual -> comparable(actual, leg))
            )
            .limit(2)
            .toList();
          // Several plausible pairings cannot establish which itinerary changed.
          if (matches.size() != 1) {
            continue;
          }
          var itinerary = matches.getFirst();
          boolean pathAlreadyOffered = itinerary
            .legs()
            .stream()
            .anyMatch(
              actual ->
                comparable(actual, leg) && actual.legGeometry().equalsExact(leg.legGeometry())
            );
          boolean eventAlreadyOnPath = itinerary
            .legs()
            .stream()
            .flatMap(actual -> actual.streetTrafficNotices().stream())
            .anyMatch(n -> EventId.of(n).equals(event));
          if (!pathAlreadyOffered && !eventAlreadyOnPath) {
            evidence.computeIfAbsent(itinerary, ignored -> new LinkedHashSet<>()).addAll(notices);
          }
        }
      }
    }
    var result = new HashMap<Itinerary, List<StreetTrafficNotice>>();
    evidence.forEach((i, notices) -> result.put(i, List.copyOf(notices)));
    return result;
  }

  private static boolean isRoutingEvent(StreetTrafficNotice notice) {
    return notice.basis().equals("FULL_CLOSURE") || notice.basis().equals("REPORTED_DELAY");
  }

  private static boolean comparable(Leg planned, Leg alternative) {
    return (
      planned.isStreetLeg() &&
      planned.hasSameMode(alternative) &&
      planned.legGeometry() != null &&
      Objects.equals(planned.from().coordinate, alternative.from().coordinate) &&
      Objects.equals(planned.to().coordinate, alternative.to().coordinate) &&
      (planned.startTime().equals(alternative.startTime()) ||
        planned.endTime().equals(alternative.endTime()))
    );
  }
}
