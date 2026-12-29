def test_personal_history_does_not_leak_between_shared_candidates():
    from goclip import feed
    from goclip.db import init, write
    from sqlalchemy import text

    init()
    with write() as c:
        c.execute(
            text(
                "INSERT INTO users(id,name,created_at) VALUES ('actor1','user1',CURRENT_TIMESTAMP),('actor2','user2',CURRENT_TIMESTAMP)"
            )
        )
        c.execute(
            text(
                "INSERT INTO videos(id,author_id,title,object_key,status,tags,created_at,updated_at) VALUES ('seen','actor2','video','a','PUBLISHED','[]',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"
            )
        )
        c.execute(
            text(
                "INSERT INTO interactions(id,user_id,video_id,type,created_at) VALUES ('watch','actor1','seen','view',CURRENT_TIMESTAMP)"
            )
        )
    feed.clear_candidates()
    assert "seen" not in [r["id"] for r in feed.recommend("actor1")]
    assert "seen" in [r["id"] for r in feed.recommend("actor2")]
