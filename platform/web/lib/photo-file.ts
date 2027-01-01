/* A picture a person chose, before it is sent: the one place that says which
   files are taken and makes a large one small. A phone's photo is 12 to 48
   megapixels and the API keeps 1600 pixels of a meal and refuses more than 12.5
   megapixels, so today's phones were refused and everybody else waited for an
   upload that was thrown away. The picture is drawn again here, so its place
   and camera do not leave the phone either; the API still rebuilds what it gets. */

export const PHOTO_ACCEPT = "image/jpeg,image/png,image/webp";
export const MEAL_SIDE = 1600;       // what the API keeps (app/food/photos.py)
export const PORTRAIT_SIDE = 2400;   // kept to be cut from again
const LARGEST = 40_000_000;

/** Why this file cannot be used, in words for the person; null when it can. */
export function photoProblem(file: Blob): string | null {
  if (!PHOTO_ACCEPT.split(",").includes(file.type)) return "That file is not a JPG, PNG or WebP picture. Please choose a photo in one of those formats.";
  return file.size > LARGEST ? "The photo is too large. Please use an image under 40 MB." : null;
}

/** The picture at most `side` pixels long, and by how much it was scaled. One
 *  that is small already, or that this browser cannot draw, goes as it is and
 *  the API decides. */
export async function smallerPhoto(photo: Blob, side: number): Promise<{ photo: Blob; scale: number }> {
  const asItIs = { photo, scale: 1 };
  const url = URL.createObjectURL(photo);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();                       // upright: the browser applies the camera's rotation
    const scale = side / Math.max(image.naturalWidth, image.naturalHeight);
    if (!(scale < 1)) return asItIs;
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(image.naturalWidth * scale);
    canvas.height = Math.round(image.naturalHeight * scale);
    const paper = canvas.getContext("2d");
    if (!paper) return asItIs;
    paper.fillStyle = "#fff";                   // a JPEG has no see-through
    paper.fillRect(0, 0, canvas.width, canvas.height);
    paper.imageSmoothingQuality = "high";
    paper.drawImage(image, 0, 0, canvas.width, canvas.height);
    const small = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.9));
    return small ? { photo: small, scale } : asItIs;
  } catch {
    return asItIs;
  } finally {
    URL.revokeObjectURL(url);
  }
}

/** What both portals send for an account's own picture: the file, and the
 *  square chosen on it, in the pixels of what is sent. */
export async function portraitForm(file: File, crop?: { x: number; y: number; size: number }): Promise<FormData> {
  const { photo, scale } = await smallerPhoto(file, PORTRAIT_SIDE);
  const body = new FormData();
  body.append("file", photo, file.name);
  if (crop) for (const [name, value] of [["crop_x", crop.x], ["crop_y", crop.y], ["crop_size", crop.size]] as const) body.append(name, String(Math.floor(value * scale)));
  return body;
}
