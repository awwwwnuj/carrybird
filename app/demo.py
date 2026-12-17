"""`flask --app wsgi seed-demo`: fill an empty DB with sample travellers, trips and items."""
from datetime import date, timedelta

import click
from flask import current_app

from .db import execute, query

PDF = b"%PDF-1.4\n% demo ticket\n%%EOF"


@click.command("seed-demo")
def seed_demo():
    if query("SELECT COUNT(*) AS n FROM trips", one=True)["n"]:
        click.echo("DB already has trips; skipping.")
        return
    import os
    path = os.path.join(current_app.config["UPLOAD_DIR"], "ticket_demo.pdf")
    with open(path, "wb") as f:
        f.write(PDF)
    d = lambda n: (date.today() + timedelta(days=n)).isoformat()
    people = [("priya@example.com", "Priya Sharma", "Delhi"), ("arjun@example.com", "Arjun Mehta", "Mumbai"),
              ("fatima@example.com", "Fatima Khan", "Dubai"), ("rohan@example.com", "Rohan Iyer", "London"),
              ("neha@example.com", "Neha Gupta", "Bengaluru")]
    ids = [execute("INSERT INTO users (email, name, city) VALUES (?,?,?)", p) for p in people]
    trips = [(ids[0], "DEL", "DXB", d(4), "Emirates", 6, "documents,electronics,clothing", 700),
             (ids[1], "BOM", "LHR", d(9), "British Airways", 4, "documents,electronics", 1200),
             (ids[2], "DXB", "COK", d(6), "Air India Express", 8, "documents,electronics,durables,food", 500),
             (ids[3], "LHR", "BLR", d(12), "Virgin Atlantic", 5, "documents,clothing,medicines", None),
             (ids[4], "BLR", "SIN", d(3), "Singapore Airlines", 3, "documents,electronics", 900),
             (ids[0], "DEL", "BOM", d(2), "IndiGo", 4, "documents,electronics,durables", 300)]
    for t in trips:
        execute("""INSERT INTO trips (user_id, from_code, to_code, depart_date, airline, capacity_kg, categories,
                   price_per_kg, ticket_path, ticket_name, status) VALUES (?,?,?,?,?,?,?,?,?,?,'verified')""",
                t + ("ticket_demo.pdf", "demo.pdf"))
    execute("""INSERT INTO trips (user_id, from_code, to_code, depart_date, airline, capacity_kg, categories,
               ticket_path, ticket_name) VALUES (?,?,?,?,?,?,?,?,?)""",
            (ids[1], "BOM", "JFK", d(15), "Air India", 5, "documents", "ticket_demo.pdf", "demo.pdf"))
    for p in [(ids[3], "DEL", "LHR", d(20), "documents", "Degree certificates for visa", 0.4, 0, 1500),
              (ids[4], "BOM", "DXB", d(14), "electronics", "iPhone 16 (sealed) for my brother", 0.6, 90000, 2000),
              (ids[2], "DXB", "DEL", None, "durables", "Philips air fryer", 4.5, 12000, 2500)]:
        execute("""INSERT INTO parcels (user_id, from_code, to_code, needed_by, category, title, weight_kg,
                   declared_value, reward) VALUES (?,?,?,?,?,?,?,?,?)""", p)
    click.echo("Seeded 5 users, 7 trips (1 pending verification), 3 items.")


def init_app(app):
    app.cli.add_command(seed_demo)
