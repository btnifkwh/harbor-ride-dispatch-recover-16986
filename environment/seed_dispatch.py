"""Compatibility entry for the synthetic incident dataset.

The builder lives in the application package so the container
image carries it.  This module re-exports the same functions
for offline tooling that addresses the dataset through the
environment package path.
"""

try:
    from environment.app.seed_data import NOW, SEED, build_dataset
    from environment.app.seed_data import dataset_digest
except ImportError:
    from app.seed_data import NOW, SEED, build_dataset, dataset_digest

__all__ = ["NOW", "SEED", "build_dataset", "dataset_digest",
           "dataset_hash"]


def dataset_hash(seed=SEED):
    return dataset_digest(seed)


if __name__ == "__main__":
    print(dataset_hash())
