package org.opentripplanner.street.model.traffic;

import java.util.Set;

public enum StreetTrafficSource {
  EVENTS,
  WORK_ZONES,
  PEMS;

  public static final Set<StreetTrafficSource> ALL = Set.of(values());
}
