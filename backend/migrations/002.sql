ALTER TABLE profiles ADD COLUMN name TEXT NOT NULL DEFAULT '';
ALTER TABLE profiles ADD COLUMN credential TEXT;
CREATE UNIQUE INDEX profiles_credential ON profiles(credential) WHERE credential IS NOT NULL;
