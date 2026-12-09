package org.opentripplanner.ext.traffic511;

import java.time.Instant;
import java.util.EnumMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Function;
import java.util.function.Predicate;
import org.opentripplanner.street.model.edge.StreetEdge;
import org.opentripplanner.street.model.traffic.StreetTrafficNotice;
import org.opentripplanner.street.model.traffic.StreetTrafficSnapshot;
import org.opentripplanner.street.model.traffic.StreetTrafficSource;
import org.opentripplanner.street.search.TraverseMode;

/**
 * Combines independently refreshed sources. Only the street writer updates this object. A routing
 * request takes one immutable view and uses it throughout the journey, even during a refresh.
 */
final class TrafficSnapshotPublisher {

  private final EnumMap<StreetTrafficSource, Update> latest = new EnumMap<>(
    StreetTrafficSource.class
  );

  Function<Instant, StreetTrafficSnapshot> replace(StreetTrafficSource source, Update update) {
    latest.put(source, update);
    var updates = Map.copyOf(latest);
    return now -> {
      var active = new EnumMap<StreetTrafficSource, StreetTrafficSnapshot>(
        StreetTrafficSource.class
      );
      updates.forEach((key, value) -> {
        if (now.isBefore(value.expiresAt()) && value.traffic() != StreetTrafficSnapshot.NONE) {
          active.put(key, value.traffic());
        }
      });
      return active.isEmpty() ? StreetTrafficSnapshot.NONE : new Combined(active);
    };
  }

  record Update(StreetTrafficSnapshot traffic, Instant expiresAt) {}

  private record Combined(
    EnumMap<StreetTrafficSource, StreetTrafficSnapshot> bySource
  ) implements StreetTrafficSnapshot {
    @Override
    public StreetTrafficSnapshot selectSources(Set<StreetTrafficSource> selected) {
      if (selected.containsAll(bySource.keySet())) {
        return this;
      }
      var retained = new EnumMap<>(bySource);
      retained.keySet().retainAll(selected);
      return retained.isEmpty() ? NONE : new Combined(retained);
    }

    @Override
    public StreetTrafficSnapshot withoutEventEffects(Predicate<StreetTrafficNotice> disabled) {
      var modified = new EnumMap<>(bySource);
      modified.replaceAll((source, snapshot) -> snapshot.withoutEventEffects(disabled));
      return modified.equals(bySource) ? this : new Combined(modified);
    }

    @Override
    public boolean mayAffectTraversal(StreetEdge edge) {
      for (var source : bySource.values()) {
        if (source.mayAffectTraversal(edge)) {
          return true;
        }
      }
      return false;
    }

    @Override
    public void forEachClosure(
      StreetEdge edge,
      TraverseMode mode,
      long fromMillis,
      long untilMillis,
      ClosureConsumer consumer
    ) {
      for (var source : bySource.values()) {
        source.forEachClosure(edge, mode, fromMillis, untilMillis, consumer);
      }
    }

    @Override
    public List<StreetTrafficNotice> notices(
      StreetEdge edge,
      TraverseMode mode,
      long start,
      long end
    ) {
      return bySource
        .values()
        .stream()
        .flatMap(s -> s.notices(edge, mode, start, end).stream())
        .distinct()
        .toList();
    }

    @Override
    public boolean isClosed(
      StreetEdge edge,
      TraverseMode mode,
      long startTimeMillis,
      long endTimeMillis
    ) {
      for (var source : bySource.values()) {
        if (source.isClosed(edge, mode, startTimeMillis, endTimeMillis)) {
          return true;
        }
      }
      return false;
    }

    @Override
    public double carSpeed(StreetEdge edge, long timeMillis, boolean arriveBy, double baseSpeed) {
      double speed = baseSpeed;
      for (var source : bySource.values()) {
        // Each source sees the original speed. Two reports of the same delay must not compound.
        speed = Math.min(speed, source.carSpeed(edge, timeMillis, arriveBy, baseSpeed));
      }
      return speed;
    }
  }
}
