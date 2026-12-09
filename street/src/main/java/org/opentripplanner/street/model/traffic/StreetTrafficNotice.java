package org.opentripplanner.street.model.traffic;

import java.time.Instant;
import org.jspecify.annotations.Nullable;
import org.locationtech.jts.geom.Geometry;

/** Provenance for a traffic report or speed observation on a traveled section of a street leg. */
public record StreetTrafficNotice(
  String source,
  String sourceId,
  String basis,
  String summary,
  @Nullable Instant reportedAt,
  @Nullable Geometry geometry,
  @Nullable Geometry closureGeometry
) {
  public StreetTrafficNotice(
    String source,
    String sourceId,
    String basis,
    String summary,
    @Nullable Instant reportedAt
  ) {
    this(source, sourceId, basis, summary, reportedAt, null, null);
  }
}
