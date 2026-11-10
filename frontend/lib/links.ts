/** A YouTube *search* for a form guide: no API key, no embed, nothing loaded from YouTube until
 *  the user follows the link. The results page offers alternatives if the first video is poor. */
export const youtubeGuideUrl = (exerciseName: string) =>
  `https://www.youtube.com/results?search_query=${encodeURIComponent(`${exerciseName} exercise proper form`)}`;
