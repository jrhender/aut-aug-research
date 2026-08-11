from h2.aei import augmentation_shares, published_tasks

HEADER = (
    "date_start,date_end,geo_id,geo_level,category_name,hierarchy_level,"
    "metric_id,value,node_name,node_external_id\n"
)


def _row(task="18924", metric="collaboration_bucket_augmentation_pct", value="51.5",
         level="0", geo="global", period="2026-05-01", category="onet"):
    return (
        f"{period},2026-06-01,GLOBAL,{geo},{category},{level},{metric},{value},"
        f"Some task,{task}\n"
    )


def _csv(tmp_path, body):
    p = tmp_path / "aei.csv"
    p.write_text(HEADER + body, encoding="utf-8")
    return p


def test_reads_the_task_level_global_augmentation_share(tmp_path):
    p = _csv(tmp_path, _row())
    assert augmentation_shares(p) == {"18924": 51.5}
    assert published_tasks(p) == {"18924"}


def test_ignores_other_hierarchy_levels(tmp_path):
    p = _csv(tmp_path, _row(task="A") + _row(task="B", level="1"))
    assert set(augmentation_shares(p)) == {"A"}


def test_ignores_other_geographies_periods_and_categories(tmp_path):
    body = (
        _row(task="A")
        + _row(task="B", geo="country")
        + _row(task="C", period="2026-04-01")
        + _row(task="D", category="request")
    )
    assert set(augmentation_shares(_csv(tmp_path, body))) == {"A"}


def test_ignores_other_metrics(tmp_path):
    body = _row(task="A") + _row(task="B", metric="collaboration_bucket_automation_pct")
    assert set(augmentation_shares(_csv(tmp_path, body))) == {"A"}
