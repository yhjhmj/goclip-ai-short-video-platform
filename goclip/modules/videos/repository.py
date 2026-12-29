from sqlalchemy import text

from goclip import telemetry


def insert_video(c, vid, author, title, description, key, url):
    c.execute(
        text(
            "INSERT INTO videos(id,author_id,title,description,object_key,media_url,status,tags,created_at,updated_at) VALUES(:id,:author,:title,:description,:key,:url,'UPLOADED','[]',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"
        ),
        dict(
            id=vid,
            author=author,
            title=title,
            description=description,
            key=key,
            url=url,
        ),
    )
    c.execute(
        text("INSERT INTO job_traces(video_id,parent) VALUES(:v,:p)"),
        {"v": vid, "p": telemetry.parent()},
    )
    c.execute(
        text("INSERT INTO python_jobs(video_id,state) VALUES(:id,'queued')"),
        {"id": vid},
    )
