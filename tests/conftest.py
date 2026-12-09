from __future__ import annotations

import pytest

from fifo_cost_tracker import runner, synth


@pytest.fixture(scope="session")
def dataset():
    return synth.generate()


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory, dataset):
    path = tmp_path_factory.mktemp("fifo-cost-tracker-data")
    synth.write_dataset(dataset, path)
    return path


@pytest.fixture(scope="session")
def seeded(data_dir):
    return runner.build_from_csv(data_dir)
