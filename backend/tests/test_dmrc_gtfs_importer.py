from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.database import Base
from backend.app.models.models import DmrcDatasetImport, DmrcStop, DmrcTrip
from backend.app.services.dmrc_gtfs_importer import import_dmrc_dataset, validate_dmrc_dataset


FILES = {
    "agency.txt": "agency_id,agency_name,agency_timezone\nDMRC,Delhi Metro,Asia/Kolkata\n",
    "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nweekday,1,1,1,1,1,0,0,20240101,20251231\n",
    "routes.txt": "route_id,route_type,route_short_name,route_long_name\nR1,1,RED,Red Line\n",
    "stops.txt": "stop_id,stop_name,stop_lat,stop_lon\nS1,Alpha,28.60,77.20\nS2,Beta,28.61,77.21\n",
    "trips.txt": "route_id,service_id,trip_id,shape_id,direction_id,trip_headsign\nR1,weekday,T1,SH1,0,Beta\n",
    "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\nT1,08:00:00,08:00:00,S1,1\nT1,08:05:00,08:05:00,S2,2\n",
    "shapes.txt": "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\nSH1,28.60,77.20,1\nSH1,28.61,77.21,2\n",
}


def _dataset(tmp_path):
    for name, content in FILES.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    return tmp_path


def test_valid_dataset_is_streaming_validated_and_expiry_is_explicit(tmp_path):
    summary = validate_dmrc_dataset(_dataset(tmp_path), today=date(2026, 1, 1))
    assert summary.valid
    assert summary.calendar_status == "EXPIRED"
    assert summary.counts["stop_times.txt"] == 2


def test_dry_run_does_not_write_and_commit_is_idempotent(tmp_path):
    dataset = _dataset(tmp_path)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        dry_run = import_dmrc_dataset(session, dataset, today=date(2026, 1, 1))
        assert dry_run.valid and not dry_run.committed
        assert session.query(DmrcDatasetImport).count() == 0

        first = import_dmrc_dataset(session, dataset, commit=True, today=date(2026, 1, 1))
        second = import_dmrc_dataset(session, dataset, commit=True, today=date(2026, 1, 1))
        assert first.committed and second.committed
        assert session.query(DmrcDatasetImport).count() == 1
        assert session.query(DmrcStop).count() == 2
        assert session.query(DmrcTrip).count() == 1
    finally:
        session.close()


def test_broken_foreign_key_and_sequence_are_rejected(tmp_path):
    dataset = _dataset(tmp_path)
    (tmp_path / "stop_times.txt").write_text(
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
        "T1,08:00:00,08:00:00,UNKNOWN,2\n"
        "T1,08:05:00,08:05:00,S2,1\n",
        encoding="utf-8",
    )
    summary = validate_dmrc_dataset(dataset, today=date(2026, 1, 1))
    assert not summary.valid
    assert any("broken reference" in error for error in summary.errors)
    assert any("invalid sequence" in error for error in summary.errors)


def test_imported_topology_routes_across_lines_with_expired_timetable(tmp_path):
    from backend.app.services.transit_service import TransitService

    dataset = _dataset(tmp_path)
    with (dataset / "routes.txt").open("a", encoding="utf-8") as routes:
        routes.write("R2,1,BLU,Blue Line\n")
    with (dataset / "trips.txt").open("a", encoding="utf-8") as trips:
        trips.write("R2,weekday,T2,SH1,0,Delta\n")
    with (dataset / "stops.txt").open("a", encoding="utf-8") as stops:
        stops.write("S3,Gamma,28.62,77.22\nS4,Delta,28.63,77.23\n")
    with (dataset / "stop_times.txt").open("a", encoding="utf-8") as times:
        times.write(
            "T2,08:10:00,08:10:00,S2,0\nT2,08:15:00,08:15:00,S3,1\n"
            "T2,08:20:00,08:20:00,S4,2\n"
        )

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        result = import_dmrc_dataset(db, dataset, commit=True, today=date(2026, 1, 1))
        assert result.committed and result.calendar_status == "EXPIRED"
        service = TransitService()
        start = service.find_nearest_stations(db, 28.60, 77.20, limit=1)[0][0]
        end = service.find_nearest_stations(db, 28.63, 77.23, limit=1)[0][0]
        assert start.sequence_order == 0
        journey = service.plan_metro_journey(db, start, end)
        assert journey["interchanges"] == 1
        assert journey["interchange_stations"] == ["Beta"]
        assert journey["line_segments"][0]["end_coordinates"] == [28.61, 77.21]
        assert journey["line_segments"][1]["stations"] == ["Beta", "Gamma", "Delta"]
        assert journey["estimated_internal_interchange_duration_min"] == 4.0
        assert journey["duration_min"] > 4.0
