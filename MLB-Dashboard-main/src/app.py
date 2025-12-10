from dash import Dash, dcc, html, Input, Output
import plotly.graph_objects as go
import pandas as pd
import sqlite3
import os

# ---------- DB CONNECTION ----------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "..", "db", "MLBDashboard.db")
BASELINE = 100  # league baseline index


def get_conn():
    return sqlite3.connect(DB_PATH)


# ---------- HELPER QUERIES ----------
def get_year_options():
    conn = get_conn()
    df = pd.read_sql("SELECT DISTINCT yearID FROM team ORDER BY yearID;", conn)
    conn.close()
    return [{"label": int(y), "value": int(y)} for y in df["yearID"]]


def get_team_options(year):
    conn = get_conn()
    df = pd.read_sql(
        "SELECT DISTINCT teamID FROM team WHERE yearID = ? ORDER BY teamID;",
        conn,
        params=[year],
    )
    conn.close()
    return [{"label": t, "value": t} for t in df["teamID"]]


def get_team_record(year, team):
    conn = get_conn()
    df = pd.read_sql(
        "SELECT W, L, Rank FROM team WHERE yearID = ? AND teamID = ?;",
        conn,
        params=[year, team],
    )
    conn.close()
    if df.empty:
        return None
    row = df.iloc[0]
    return int(row["W"]), int(row["L"]), int(row["Rank"])


def get_overview_df(year, team):
    """
    Figure 1 – SP, RP, H vs baseline.
    SP/RP use FIP- (lower is better): diff = 100 - FIP-
    H uses OPS+ (higher is better):   diff = OPS+ - 100
    """
    conn = get_conn()

    sp = pd.read_sql(
        """
        SELECT AVG("fip-") AS value
        FROM pitcher
        WHERE yearID = ? AND teamID = ? AND POS = 'SP';
        """,
        conn,
        params=[year, team],
    )["value"][0]

    rp = pd.read_sql(
        """
        SELECT AVG("fip-") AS value
        FROM pitcher
        WHERE yearID = ? AND teamID = ? AND POS = 'RP';
        """,
        conn,
        params=[year, team],
    )["value"][0]

    h = pd.read_sql(
        """
        SELECT AVG("ops+") AS value
        FROM batter
        WHERE yearID = ? AND teamID = ?;
        """,
        conn,
        params=[year, team],
    )["value"][0]

    conn.close()

    data = [
        {"group": "SP", "metric": sp, "diff": BASELINE - sp},
        {"group": "RP", "metric": rp, "diff": BASELINE - rp},
        {"group": "H",  "metric": h,  "diff": h - BASELINE},
    ]
    return pd.DataFrame(data)


def get_breakdown_df(year, team, group):
    """
    Figure 2 – dropdown breakdown chart.
    - SP/RP: by throws (R/L), metric FIP-
    - H: by position (1B,2B,3B,SS,OF,C,DH), metric OPS+
    """
    conn = get_conn()

    if group in ["SP", "RP"]:
        team_df = pd.read_sql(
            """
            SELECT throws AS category,
                   AVG("fip-") AS team_value
            FROM pitcher
            WHERE yearID = ? AND teamID = ? AND POS = ?
            GROUP BY throws;
            """,
            conn,
            params=[year, team, group],
        )

        league_df = pd.read_sql(
            """
            SELECT throws AS category,
                   AVG("fip-") AS league_value
            FROM pitcher
            WHERE yearID = ? AND POS = ?
            GROUP BY throws;
            """,
            conn,
            params=[year, group],
        )
    else:  # group == "H"
        positions = ("'1B','2B','3B','SS','OF','C','DH'")
        team_df = pd.read_sql(
            f"""
            SELECT POS AS category,
                   AVG("ops+") AS team_value
            FROM batter
            WHERE yearID = ? AND teamID = ?
              AND POS IN ({positions})
            GROUP BY POS;
            """,
            conn,
            params=[year, team],
        )

        league_df = pd.read_sql(
            f"""
            SELECT POS AS category,
                   AVG("ops+") AS league_value
            FROM batter
            WHERE yearID = ?
              AND POS IN ({positions})
            GROUP BY POS;
            """,
            conn,
            params=[year],
        )

    conn.close()
    return pd.merge(team_df, league_df, on="category", how="inner")


# ---------- DASH APP ----------
app = Dash(__name__)

year_options = get_year_options()
default_year = year_options[-1]["value"]
team_options = get_team_options(default_year)
default_team = team_options[0]["value"] if team_options else None

app.layout = html.Div(
    style={"margin": "20px"},
    children=[
        html.H2("MLB Team Overview Dashboard"),

        # Controls row
        html.Div(
            style={"display": "flex", "gap": "20px"},
            children=[
                html.Div(
                    style={"width": "150px"},
                    children=[
                        html.Label("Season (year)"),
                        dcc.Dropdown(
                            id="year-dropdown",
                            options=year_options,
                            value=default_year,
                            clearable=False,
                        ),
                    ],
                ),
                html.Div(
                    style={"width": "180px"},
                    children=[
                        html.Label("Team"),
                        dcc.Dropdown(
                            id="team-dropdown",
                            options=team_options,
                            value=default_team,
                            clearable=False,
                        ),
                    ],
                ),
                html.Div(
                    style={"width": "260px"},
                    children=[
                        html.Label("Group for Figure 2"),
                        dcc.Dropdown(
                            id="group-dropdown",
                            options=[
                                {"label": "Starting Pitchers (SP)", "value": "SP"},
                                {"label": "Relief Pitchers (RP)", "value": "RP"},
                                {"label": "Hitters (H)", "value": "H"},
                            ],
                            value="H",
                            clearable=False,
                        ),
                    ],
                ),
            ],
        ),

        html.Br(),

        # Figure 1
        dcc.Graph(id="overview-fig"),
        html.Div(id="record-text", style={"fontSize": "18px", "marginTop": "10px"}),

        html.Hr(),

        # Figure 2
        dcc.Graph(id="breakdown-fig"),
    ],
)


# ---------- CALLBACKS ----------
@app.callback(
    Output("team-dropdown", "options"),
    Output("team-dropdown", "value"),
    Input("year-dropdown", "value"),
)
def update_team_dropdown(year):
    options = get_team_options(year)
    value = options[0]["value"] if options else None
    return options, value


@app.callback(
    Output("overview-fig", "figure"),
    Output("record-text", "children"),
    Input("year-dropdown", "value"),
    Input("team-dropdown", "value"),
)
def update_overview(year, team):
    if team is None:
        return go.Figure(), ""

    df = get_overview_df(year, team)
    colors = ["green" if d >= 0 else "red" for d in df["diff"]]

    fig = go.Figure()
    fig.add_bar(
        x=df["group"],
        y=df["diff"],
        marker_color=colors,
        text=[f"{m:.1f}" for m in df["metric"]],
        textposition="outside",
        name="Difference vs 100",
    )
    fig.update_layout(
        title="Figure 1 – SP / RP / H vs League Baseline (100)",
        xaxis_title="Group",
        yaxis_title="Difference from 100 (positive = better)",
    )

    record = get_team_record(year, team)
    if record is None:
        text = ""
    else:
        W, L, Rank = record
        text = f"W/L: {W} / {L}   |   Standing: {Rank}"

    return fig, text


@app.callback(
    Output("breakdown-fig", "figure"),
    Input("year-dropdown", "value"),
    Input("team-dropdown", "value"),
    Input("group-dropdown", "value"),
)
def update_breakdown(year, team, group):
    if team is None:
        return go.Figure()

    df = get_breakdown_df(year, team, group)

    fig = go.Figure()
    fig.add_bar(
        x=df["category"],
        y=df["league_value"],
        name="League Average",
        marker_color="red",
    )
    fig.add_bar(
        x=df["category"],
        y=df["team_value"],
        name="Team Average",
        marker_color="black",
    )

    metric_name = "FIP-" if group in ["SP", "RP"] else "OPS+"
    x_label = "Throws (R/L)" if group in ["SP", "RP"] else "Position"

    fig.update_layout(
        barmode="group",
        title=f"Figure 2 – {group} breakdown: Team vs League ({metric_name})",
        xaxis_title=x_label,
        yaxis_title=metric_name,
    )

    return fig


# ---------- RUN ----------
if __name__ == "__main__":
    app.run(debug=True)
