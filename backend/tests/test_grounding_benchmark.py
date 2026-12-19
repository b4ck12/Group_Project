"""Pytest suite verifying TASK-413 Grounding Benchmark (100 Prompts, >=98% verified, 0% fake)."""

import pytest

from app.ai_agents.grounding.map_verifier import (
    MapVerifierService,
    PlaceCandidateInput,
    VerificationStatus,
)
from tests.evaluation.grounding_benchmark import (
    DEFAULT_VISIT_END,
    DEFAULT_VISIT_START,
    MIN_VERIFICATION_RATE,
    FixtureGooglePlacesService,
    FixtureOSMNominatimClient,
    build_100_benchmark_prompts,
    build_adversarial_hallucination_candidates,
    run_grounding_benchmark,
)


def test_benchmark_dataset_contains_100_unique_prompts_across_5_cities():
    prompts = build_100_benchmark_prompts()
    assert len(prompts) == 100

    unique_texts = {p.prompt_text for p in prompts}
    assert len(unique_texts) == 100

    cities = {p.city for p in prompts}
    assert cities == {"Đà Nẵng", "Hà Nội", "TP.HCM", "Bangkok", "Singapore"}
    for city in cities:
        assert sum(1 for p in prompts if p.city == city) == 20


@pytest.mark.asyncio
async def test_100_prompts_grounding_benchmark_meets_kpi_and_zero_hallucinations():
    report = await run_grounding_benchmark(live=False, max_concurrency=15)

    assert report.passed is True
    assert report.total_prompts == 100
    assert report.total_real_candidates == 300
    assert report.verification_rate >= MIN_VERIFICATION_RATE
    assert report.adversarial_fake_candidates == 20
    assert report.hallucinated_accepted == 0
    assert report.hallucination_rate == 0.0
    assert set(report.per_city.keys()) == {"Đà Nẵng", "Hà Nội", "TP.HCM", "Bangkok", "Singapore"}
    for city_metrics in report.per_city.values():
        assert city_metrics.verification_rate >= MIN_VERIFICATION_RATE


@pytest.mark.asyncio
async def test_map_verifier_rejects_every_adversarial_fake_poi():
    verifier = MapVerifierService(
        places_service=FixtureGooglePlacesService(),
        osm_client=FixtureOSMNominatimClient(),
        require_verified_hours=True,
    )
    fakes = build_adversarial_hallucination_candidates()
    assert len(fakes) == 20

    for cand in fakes:
        res = await verifier.verify_place(cand)
        assert res.is_verified is False
        assert res.status == VerificationStatus.NOT_FOUND

    # Kiểm tra thêm case synthetic place_id bị từ chối tuyệt đối
    synthetic = PlaceCandidateInput(
        place_name="Quán Ăn Tự Bịa 999",
        place_ref_id="gmaps_place",
        destination="Đà Nẵng",
        visit_start=DEFAULT_VISIT_START,
        visit_end=DEFAULT_VISIT_END,
    )
    syn_res = await verifier.verify_place(synthetic)
    assert syn_res.is_verified is False
