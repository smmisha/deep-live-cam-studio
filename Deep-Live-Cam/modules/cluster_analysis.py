import numpy as np
from sklearn.cluster import KMeans
from typing import Any, Tuple


def find_cluster_centroids(embeddings, max_k=10) -> Any:
    n_samples = len(embeddings)
    if n_samples == 0:
        raise ValueError("embeddings must not be empty")
    if max_k < 1:
        raise ValueError("max_k must be at least 1")

    max_k = min(max_k, n_samples)
    if max_k == 1:
        kmeans = KMeans(n_clusters=1, random_state=0)
        kmeans.fit(embeddings)
        return kmeans.cluster_centers_

    inertia = []
    cluster_centroids = []
    k_range = range(1, max_k + 1)

    for k in k_range:
        kmeans = KMeans(n_clusters=k, random_state=0)
        kmeans.fit(embeddings)
        inertia.append(kmeans.inertia_)
        cluster_centroids.append({"k": k, "centroids": kmeans.cluster_centers_})

    diffs = [inertia[i] - inertia[i + 1] for i in range(len(inertia) - 1)]
    optimal_centroids = cluster_centroids[diffs.index(max(diffs)) + 1]["centroids"]

    return optimal_centroids


def find_closest_centroid(centroids: list, normed_face_embedding) -> Tuple[int, Any]:
    try:
        centroids_arr = np.asarray(centroids)
        emb_arr = np.asarray(normed_face_embedding)
        if centroids_arr.size == 0 or emb_arr.size == 0:
            return -1, None
        similarities = np.dot(centroids_arr, emb_arr)
        closest_centroid_index = int(np.argmax(similarities))
        return closest_centroid_index, centroids_arr[closest_centroid_index]
    except (ValueError, TypeError):
        return -1, None
