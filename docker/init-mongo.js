// PyMongo authenticates against admin when the URI has no database name.
db.getSiblingDB("admin").createUser({
    user: process.env.MONGODB_USERNAME,
    pwd: process.env.MONGODB_PASS,
    roles: [{ role: "readWrite", db: "tikit" }],
});
