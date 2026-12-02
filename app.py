"""
Simple demo web app for the AWS high-availability project.

What it does:
  /        -> a web page showing which server answered, plus a visit counter
  /health  -> a tiny "I'm alive" check used by the load balancer

It runs on your laptop with no setup. When the DB_* environment variables
are set (later, on AWS), the counter is stored in a MySQL database (RDS).
"""
import os
import socket
import urllib.request

from flask import Flask

app = Flask(__name__)

# Used only when no database is configured (your laptop, early AWS phases)
memory_counter = {"count": 0}


def get_server_info():
    """Ask AWS which EC2 server this is. Falls back to the laptop name."""
    base = "http://169.254.169.254/latest"
    try:
        token_req = urllib.request.Request(
            base + "/api/token",
            method="PUT",
            headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"},
        )
        token = urllib.request.urlopen(token_req, timeout=1).read().decode()

        def fetch(path):
            req = urllib.request.Request(
                base + "/meta-data/" + path,
                headers={"X-aws-ec2-metadata-token": token},
            )
            return urllib.request.urlopen(req, timeout=1).read().decode()

        return fetch("instance-id"), fetch("placement/availability-zone")
    except Exception:
        return socket.gethostname(), "not-on-aws"


def next_visit_count():
    """Add 1 to the visit counter and return it, plus where it is stored."""
    host = os.environ.get("DB_HOST")
    if not host:
        memory_counter["count"] += 1
        return memory_counter["count"], "memory (no database yet)"

    import pymysql  # imported here so the app runs even before it is installed

    conn = pymysql.connect(
        host=host,
        user=os.environ.get("DB_USER", "admin"),
        password=os.environ.get("DB_PASSWORD", ""),
        database=os.environ.get("DB_NAME", "appdb"),
        connect_timeout=3,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                "CREATE TABLE IF NOT EXISTS visits ("
                "id INT PRIMARY KEY, count INT NOT NULL)"
            )
            cur.execute(
                "INSERT INTO visits (id, count) VALUES (1, 1) "
                "ON DUPLICATE KEY UPDATE count = count + 1"
            )
            cur.execute("SELECT count FROM visits WHERE id = 1")
            count = cur.fetchone()[0]
        conn.commit()
        return count, "RDS MySQL database"
    finally:
        conn.close()


@app.route("/")
def home():
    instance_id, zone = get_server_info()
    try:
        count, stored_in = next_visit_count()
    except Exception as exc:
        count, stored_in = "unavailable", "database error: " + str(exc)

    return f"""
    <html>
      <head><title>AWS HA Demo</title></head>
      <body style="font-family: Arial; max-width: 600px; margin: 40px auto;">
        <h1>AWS High Availability Demo</h1>
        <p><b>Server (instance ID):</b> {instance_id}</p>
        <p><b>Availability Zone:</b> {zone}</p>
        <p><b>Total visits:</b> {count}</p>
        <p><b>Counter stored in:</b> {stored_in}</p>
        <p>Refresh the page. With a load balancer, the server may change.</p>
      </body>
    </html>
    """


@app.route("/health")
def health():
    # Deliberately does NOT touch the database: if the DB is briefly down,
    # we do not want the load balancer to mark every server as dead.
    return "ok", 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
