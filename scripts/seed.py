"""Synthetic fixtures only for the isolated mysql lab in scripts/lab.py."""

import json

from lab import init, lab

from goclip.db import engine


def seed():
    init()
    assert (
        engine.url.database == "lab"
        and engine.url.host == "127.0.0.1"
        and engine.url.port == 15433
    )
    with engine.connect() as c:
        sizes = [
            c.exec_driver_sql(
                f"SELECT COUNT(*) FROM {table} WHERE id LIKE '{prefix}%%'"
            ).scalar()
            for table, prefix in [
                ("users", "su"),
                ("videos", "sv"),
                ("interactions", "se"),
            ]
        ]
        if (
            sizes == [100000, 100000, 1000000]
            and c.exec_driver_sql(
                "SELECT COUNT(*) FROM video_terms WHERE video_id LIKE 'sv%%'"
            ).scalar()
            >= 100000
        ):
            print("Existing fixtures:", sizes, flush=True)
            return
    with engine.begin() as c:
        sql = c.exec_driver_sql
        sql("CREATE TEMPORARY TABLE seq (n INT PRIMARY KEY)")
        sql(
            "INSERT INTO seq WITH digits(n) AS (SELECT 0 UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8 UNION ALL SELECT 9) SELECT a.n+10*b.n+100*c.n+1000*d.n+10000*e.n FROM digits a CROSS JOIN digits b CROSS JOIN digits c CROSS JOIN digits d CROSS JOIN digits e"
        )
        sql(
            "INSERT IGNORE INTO users(id,name,created_at) SELECT CONCAT('su',n),CONCAT('lab-user-',n),NOW() FROM seq"
        )
        sql("""INSERT IGNORE INTO videos(id,author_id,title,object_key,tags,status,play_count,created_at,updated_at)
            SELECT CONCAT('sv',n),CONCAT('su',n DIV 10),CONCAT(topic,' lesson ',n),'fixture',JSON_ARRAY(topic),'PUBLISHED',10,NOW()-INTERVAL n SECOND,NOW()
            FROM (SELECT n,ELT(MOD(n,6)+1,'Redis','Python','旅行','MySQL','后端','AI') topic FROM seq) q""")
        sql(
            "INSERT IGNORE INTO video_terms SELECT LOWER(SUBSTRING_INDEX(title,' ',1)),id,created_at FROM videos WHERE id LIKE 'sv%%'"
        )
    for i in range(10):
        with engine.begin() as c:
            c.exec_driver_sql(
                f"""INSERT IGNORE INTO interactions SELECT CONCAT('se{i}_',n),CONCAT('su',n),CONCAT('sv',MOD(n*17+{i}*97,100000)),'view', NOW()-INTERVAL {i} MINUTE FROM seq"""
            )
        print((i + 1) * 100000, flush=True)
    with engine.connect() as c:
        sizes = [
            c.exec_driver_sql(
                f"SELECT COUNT(*) FROM {table} WHERE id LIKE '{prefix}%%'"
            ).scalar()
            for table, prefix in [
                ("users", "su"),
                ("videos", "sv"),
                ("interactions", "se"),
            ]
        ]
        assert sizes == [100000, 100000, 1000000], sizes
        print(sizes)
        for label, query in [
            (
                "indexed",
                "SELECT * FROM videos WHERE status='PUBLISHED' ORDER BY popularity DESC,id DESC LIMIT 60",
            ),
            (
                "original",
                "SELECT * FROM videos WHERE status='PUBLISHED' ORDER BY like_count*3+favorite_count*4+play_count DESC LIMIT 100",
            ),
            (
                "history",
                "SELECT * FROM interactions WHERE user_id='su23' ORDER BY created_at DESC LIMIT 80",
            ),
        ]:
            (lab / (label + ".json")).write_text(
                json.dumps(
                    [dict(r) for r in c.exec_driver_sql("EXPLAIN " + query).mappings()],
                    default=str,
                )
            )


if __name__ == "__main__":
    seed()
