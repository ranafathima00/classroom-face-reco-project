"""Check the trained LBPH model against the saved registration photos.

Run:
    python check_model.py

It prints, for every saved face photo, the true student and what the model
predicts. Accuracy near 100% means the model is healthy; lots of wrong names
means you need more/better photos or a stricter threshold.
"""

from biometrics import load_face_image
from config import absolute_from_relative
from database import db_connection
from recognition import _load_model_and_meta, _prepare_gray


def main() -> None:
    model, meta = _load_model_and_meta()
    labels = meta.get("labels", {})
    threshold = float(meta.get("threshold", 0))

    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT s.name, s.roll_number, f.file_path
            FROM face_images f
            JOIN students s ON s.id = f.student_id
            ORDER BY s.roll_number, f.id
            """
        ).fetchall()

    correct = 0
    total = 0
    print(f"threshold = {threshold}\n")
    for row in rows:
        path = absolute_from_relative(row["file_path"])
        image = load_face_image(path)
        if image is None:
            print(f"SKIP  {row['roll_number']}  {path.name} (unreadable)")
            continue

        label, confidence = model.predict(_prepare_gray(image))
        predicted = labels.get(str(label), {}).get("name", "Unknown")
        if confidence > threshold:
            predicted = "Unknown"
        ok = predicted == row["name"]
        total += 1
        correct += int(ok)
        print(
            f"{'OK  ' if ok else 'WRONG'} true={row['name']:<18} "
            f"pred={predicted:<18} conf={confidence:6.1f}  {path.name}"
        )

    if total:
        print(f"\naccuracy = {correct}/{total} = {correct / total * 100:.1f}%")
    else:
        print("No photos to test.")


if __name__ == "__main__":
    main()
