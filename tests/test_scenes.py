"""Changes of scene found by the model: its windows, and what it says of a cut, a dissolve and a still shot."""

import numpy as np
import pytest

from vaquero import scenes


def scene(seed: int) -> np.ndarray:
    rough = np.random.default_rng(seed).uniform(0, 255, (180, 320, 3)).astype(np.float32)
    return scenes.cv2.GaussianBlur(rough, (0, 0), 25) * 6 % 255


def pictures(frames: list[np.ndarray]) -> list[np.ndarray]:
    return [scenes.picture(f.clip(0, 255).astype(np.uint8)) for f in frames]


@pytest.mark.parametrize("at", [1, 30, 49, 50, 51, 130])
def test_a_cut_is_found_wherever_it_falls_in_the_model_s_windows(at: int) -> None:
    ((first, last),) = scenes.find_changes(pictures([scene(1)] * at + [scene(2)] * (150 - at)))

    assert at - 2 <= first <= last <= at + 1


def test_a_dissolve_is_found_as_one_change() -> None:
    a, b = scene(1), scene(2)
    mixed = [a + (b - a) * (k + 1) / 13 for k in range(12)]

    ((first, last),) = scenes.find_changes(pictures([a] * 40 + mixed + [b] * 40))

    assert 38 <= first < last <= 54


def test_nothing_is_found_where_nothing_changes() -> None:
    assert scenes.find_changes(pictures([scene(1)] * 70)) == []
    assert scenes.find_changes([]) == []


def test_a_picture_is_small_and_in_the_model_s_color_order() -> None:
    blue = np.zeros((90, 160, 3), np.uint8)
    blue[..., 0] = 200

    assert scenes.picture(blue).shape == (scenes.HEIGHT, scenes.WIDTH, 3)
    assert scenes.picture(blue)[0, 0].tolist() == [0, 0, 200]


def test_only_the_pictures_asked_for_are_looked_at_and_the_rest_is_context() -> None:
    shown = pictures([scene(1)] * 60 + [scene(2)] * 60 + [scene(3)] * 60)
    whole = scenes.find_changes(shown)

    assert len(whole) == 2
    assert scenes.find_changes(shown, 40, 80) == whole[:1]
    assert scenes.find_changes(shown, 100, 180) == whole[1:]
    assert scenes.find_changes(shown, 70, 110) == []


@pytest.mark.parametrize("flash", [lambda s: s * 0.3, lambda s: np.full_like(s, 250.0)])
def test_light_that_flickers_or_flashes_is_not_a_change_of_scene(flash) -> None:
    room = scene(1)
    flicker = [flash(room) if k // 3 % 2 else room for k in range(36)]

    assert scenes.find_changes(pictures([room] * 40 + flicker + [room] * 40)) == []


def test_a_change_of_scene_right_after_a_flash_is_still_found() -> None:
    white = np.full((180, 320, 3), 250.0)

    found = scenes.find_changes(pictures([scene(1)] * 50 + [white] * 2 + [scene(2)] * 50))

    assert found and 47 <= found[0][0] and found[-1][1] <= 54


@pytest.mark.parametrize("bars", [np.s_[:, 110:-110], np.s_[23:-23]])
def test_black_bars_do_not_make_two_scenes_the_same(bars) -> None:
    def dim(seed: int, light: float = 40.0) -> np.ndarray:
        s, framed = scene(seed), np.zeros((180, 320, 3))
        framed[bars] = ((s - s.mean()) / s.std() * light / 10 + light)[bars]
        return framed

    room, other, darker = pictures([dim(1), dim(2), dim(1, 35.0)])

    assert not scenes._alike([room], [other])
    assert scenes._alike([room], [darker])


def test_the_caller_is_asked_before_each_run_of_the_model() -> None:
    asked = []

    scenes.find_changes(pictures([scene(1)] * 120), tick=lambda: asked.append(True))

    assert len(asked) == 3
