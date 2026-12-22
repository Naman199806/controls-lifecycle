-- 0319 Floor settings follow the person (brief 319). Additive: glove mode and glare mode join the language in
-- user_locale (0060), under the same row-level security (a member writes only their own row). A person may set glove
-- or glare without ever choosing a language, so locale may now be empty (= the company default). NULL = never chosen.
-- Display only: it never changes a rule, a verdict or a part number. Nothing here touches a PLC, MES or CMMS.

alter table user_locale alter column locale drop not null;
alter table user_locale add column glove boolean;
alter table user_locale add column glare boolean;
