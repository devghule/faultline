from datetime import UTC, datetime, timedelta

from faultline_api.jobs import refresh_due

ON_THE_HOUR = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)


def test_refresh_backs_off_as_the_incident_goes_quiet() -> None:
    def due_minutes(quiet: timedelta) -> int:
        return sum(
            refresh_due(
                ON_THE_HOUR + timedelta(minutes=m), ON_THE_HOUR + timedelta(minutes=m) - quiet
            )
            for m in range(60)
        )

    assert due_minutes(timedelta(minutes=2)) == 60  # active: every minute
    assert due_minutes(timedelta(minutes=30)) == 12  # quiet: every 5 minutes
    assert due_minutes(timedelta(hours=3)) == 4  # long quiet: every 15 minutes
