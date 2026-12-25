"""Rule-based comparison of waiting, moving and returning after a drop-off.

Only the demo uses this module for now, and every number in SCENARIOS is invented.
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

# Assumptions to replace with the driver's own figures.
HOURLY_VALUE = 20_000  # won per hour without a passenger
COST_PER_KM = 150  # won
MIN_SAMPLES = 10  # past waits needed before a wait time is trusted

router = APIRouter(prefix="/api/demo", tags=["demo"])


class Candidate(BaseModel):
    kind: Literal["wait", "move", "return"]
    area: str
    move_minutes: int = Field(ge=0)
    distance_km: float = Field(ge=0)
    toll: int = Field(ge=0)
    wait_minutes: int | None = Field(default=None, ge=0)
    samples: int = Field(default=0, ge=0)


def compare(candidates: list[Candidate]) -> dict:
    """Rank candidates by the cost of reaching the next pickup, lowest first.

    One poorly known wait would make the totals incomparable, so in that case
    every candidate is compared on moving cost alone.
    """
    if not candidates:
        raise ValueError("At least one candidate is required")
    use_history = all(c.wait_minutes is not None and c.samples >= MIN_SAMPLES for c in candidates)
    ranked = []
    for candidate in candidates:
        minutes = candidate.move_minutes + (candidate.wait_minutes if use_history else 0)
        driving = round(candidate.distance_km * COST_PER_KM)
        ranked.append({
            **candidate.model_dump(),
            "minutes": minutes,
            "driving_cost": driving,
            "cost": round(minutes * HOURLY_VALUE / 60) + driving + candidate.toll,
        })
    ranked.sort(key=lambda item: (item["cost"], item["minutes"]))
    return {"basis": "history" if use_history else "moving_cost", "candidates": ranked}


def candidate(kind, area, move, km, toll, wait, samples) -> Candidate:
    return Candidate(kind=kind, area=area, move_minutes=move, distance_km=km, toll=toll,
                     wait_minutes=wait, samples=samples)


SCENARIOS = [
    {
        "id": "seoul", "label": "서울 안에서 하차", "place": "강남구 역삼동", "time": "금요일 22:40",
        "candidates": [
            candidate("wait", "강남구 역삼동", 0, 0, 0, 14, 38),
            candidate("move", "서초구 서초동", 9, 2.8, 0, 11, 24),
            candidate("move", "용산구 이태원동", 18, 6.4, 0, 9, 17),
        ],
    },
    {
        "id": "airport", "label": "공항에서 하차", "place": "인천국제공항", "time": "토요일 01:45",
        "candidates": [
            candidate("return", "강서구 공항동", 36, 38, 3200, 24, 21),
            candidate("return", "마포구 서교동", 47, 52, 3200, 8, 29),
            candidate("return", "영등포구 여의도동", 49, 54, 3200, 19, 12),
        ],
    },
    {
        "id": "sparse", "label": "기록이 적을 때", "place": "경기 성남시 판교역", "time": "화요일 15:10",
        "candidates": [
            candidate("return", "서초구 양재동", 21, 13, 0, 12, 4),
            candidate("return", "강남구 수서동", 19, 14, 1100, None, 0),
            candidate("return", "송파구 잠실동", 28, 18, 0, 16, 6),
        ],
    },
]


@router.get("/recommendations")
def demo_recommendations():
    return {
        "sample": True,
        "assumptions": {
            "hourly_value": HOURLY_VALUE, "cost_per_km": COST_PER_KM, "min_samples": MIN_SAMPLES,
        },
        "scenarios": [
            {**scenario, **compare(scenario["candidates"])} for scenario in SCENARIOS
        ],
    }
