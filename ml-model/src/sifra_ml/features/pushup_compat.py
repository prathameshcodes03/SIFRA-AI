"""MediaPipe-33 -> REHAB24-6 (26-joint) compatibility boundary.

The Push-up sequence model was trained on the REHAB24-6 26-joint skeleton.
MediaPipe Pose exposes 33 landmarks, and 13 of the required REHAB joints have
no genuine MediaPipe equivalent. Adapting would therefore require fabricating
joints, so :func:`adapt_mediapipe33_to_rehab26` refuses by design.

The REHAB joint names come from the dataset's published ``joints_names.txt``
(Zenodo record 13305826). The original ``pushup_compat`` source was deleted
with ``ml-model/src`` and could not be recovered from Git, stashes or backups;
the conservative landmark selection below is a reconstruction of the stated
compatibility contract (13 mapped, 13 unmappable, 104 impacted features, 111
exact features). The refusal behaviour is the safety-critical part.
"""
from __future__ import annotations

import numpy as np

FEATURES_PER_LANDMARK = 8
TOTAL_PUSHUP_FEATURES = 215

# REHAB joint label -> MediaPipe Pose landmark index. Only joints with a
# genuine, unambiguous MediaPipe equivalent are mapped; hands and toes are
# deliberately excluded because MediaPipe's facial/hand/foot points do not
# represent the Motive skeleton's joints.
MAPPED_REHAB_JOINTS: dict[str, int] = {
    "Head": 0,
    "LeftShoulder": 11,
    "RightShoulder": 12,
    "LeftArm": 13,
    "RightArm": 14,
    "LeftForeArm": 15,
    "RightForeArm": 16,
    "LeftUpLeg": 23,
    "RightUpLeg": 24,
    "LeftLeg": 25,
    "RightLeg": 26,
    "LeftFoot": 27,
    "RightFoot": 28,
}

# REHAB24-6 joints with no reliable MediaPipe equivalent. Fabricating them
# would silently corrupt the 26-joint model input.
UNMAPPABLE_REHAB_JOINTS: list[str] = [
    "Hips",
    "Spine",
    "Spine1",
    "Neck",
    "Head_end",
    "LeftHand",
    "LeftHand_end",
    "RightHand",
    "RightHand_end",
    "LeftToeBase",
    "LeftToeBase_end",
    "RightToeBase",
    "RightToeBase_end",
]

N_REHAB_JOINTS = len(MAPPED_REHAB_JOINTS) + len(UNMAPPABLE_REHAB_JOINTS)


class IncompatibleSchemaError(ValueError):
    """Raised when a source schema cannot be honestly adapted."""


def mapping_report() -> dict:
    """Describe what can and cannot be mapped between the two skeletons."""
    unmappable = {
        index: name for index, name in enumerate(UNMAPPABLE_REHAB_JOINTS)
    }
    return {
        "source_schema": "mediapipe33_xyz_visibility",
        "target_schema": "rehab24_6_26joint_xy",
        "n_source_landmarks": 33,
        "n_target_joints": N_REHAB_JOINTS,
        "n_mapped": len(MAPPED_REHAB_JOINTS),
        "n_unmappable": len(UNMAPPABLE_REHAB_JOINTS),
        "features_per_landmark": FEATURES_PER_LANDMARK,
        "features_impacted": len(UNMAPPABLE_REHAB_JOINTS) * FEATURES_PER_LANDMARK,
        "features_available_exactly": TOTAL_PUSHUP_FEATURES
        - len(UNMAPPABLE_REHAB_JOINTS) * FEATURES_PER_LANDMARK,
        "mapped_rehab_joints": dict(MAPPED_REHAB_JOINTS),
        "unmappable_rehab_joints": unmappable,
        "adaptable": False,
    }


def adapt_mediapipe33_to_rehab26(landmarks) -> np.ndarray:
    """Refuse to fabricate the 13 missing REHAB joints from MediaPipe input."""
    array = np.asarray(landmarks, dtype=float)
    if array.ndim != 3 or array.shape[-1] < 2:
        raise ValueError("landmarks must have shape (frames, joints, >=2)")
    if array.shape[1] != 33:
        raise ValueError(
            f"expected 33 MediaPipe landmarks, got {array.shape[1]}"
        )

    report = mapping_report()
    missing = ", ".join(report["unmappable_rehab_joints"].values())
    raise IncompatibleSchemaError(
        "Cannot adapt MediaPipe-33 to the REHAB24-6 26-joint schema without "
        f"fabricating joints: {missing}."
    )
