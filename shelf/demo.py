"""Optional online smoke test. All four inputs are fixed, fictional examples."""
from .search import embed


def test_service(cfg):
    vectors = embed(cfg, [
        "雨后怎样给阳台上的盆栽排水，避免根部腐烂",
        "展览讲解员根据儿童的提问改写介绍词",
        "骑行路线中的桥梁维护和道路绕行",
        "昨天那场暴雨之后花盆里全是水，我怕花死掉，该怎么办",
    ])
    scores = [sum(x*y for x, y in zip(v, vectors[-1])) for v in vectors[:-1]]
    return {"synthetic": True, "dimensions": len(vectors[0]),
            "best": ("plants", "museum", "cycling")[scores.index(max(scores))],
            "cosine": [round(x, 3) for x in scores]}
