export const MIN_PASSWORD_LENGTH = 8;
export const MAX_PASSWORD_LENGTH = 256;

export function validateNewPassword(password, previous) {
  if (typeof password !== 'string' || password.length > MAX_PASSWORD_LENGTH * 2) {
    throw new Error(`Use a password with ${MIN_PASSWORD_LENGTH}–${MAX_PASSWORD_LENGTH} characters.`);
  }
  const length = Array.from(password).length;
  if (length < MIN_PASSWORD_LENGTH || length > MAX_PASSWORD_LENGTH || !password.trim()) {
    throw new Error(`Use ${MIN_PASSWORD_LENGTH}–${MAX_PASSWORD_LENGTH} characters with at least one non-space character.`);
  }
  if (password === previous) throw new Error('Choose a password different from the current password.');
}
