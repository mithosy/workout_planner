import { initials, type Profile } from "@/lib/profile";
import { UserIcon } from "./icons";

/** The user's photo, else their initials, else a generic person icon. Decorative by default. */
export function Avatar({ profile, size = 36 }: { profile: Profile; size?: number }) {
  const style = { width: size, height: size, fontSize: Math.round(size * 0.38) };
  if (profile.photo) {
    // eslint-disable-next-line @next/next/no-img-element -- a local data URL, not a remote asset
    return <img className="avatar" src={profile.photo} alt="" style={style} />;
  }
  const text = initials(profile.name);
  return (
    <span className="avatar avatar-initials" style={style} aria-hidden="true">
      {text || <UserIcon />}
    </span>
  );
}
