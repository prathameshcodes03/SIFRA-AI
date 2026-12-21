const express = require("express");
const router = express.Router();

const { protectRoute } = require("../Middlewares/auth.middleware");

const {
  createWorkout,
  completeWorkout,
  getWorkoutStats,
  getAllWorkouts,
  getWorkoutById,
  updateWorkout,
  deleteWorkout,
} = require("../Controllers/workout.controller");

const { workoutMutationLimiter } = require("../Middlewares/rateLimiter");

router.get("/stats", protectRoute, getWorkoutStats);

// Mutation routes: rate-limited per authenticated user.
router.post("/complete", protectRoute, workoutMutationLimiter, completeWorkout);

router.post(
  "/:id/complete",
  protectRoute,
  workoutMutationLimiter,
  completeWorkout,
);

router.post("/", protectRoute, workoutMutationLimiter, createWorkout);

router.get("/", protectRoute, getAllWorkouts);

// Single workout by id (owner-only). Declared after /stats so that static
// paths keep priority.
router.get("/:id", protectRoute, getWorkoutById);

router.put("/:id", protectRoute, workoutMutationLimiter, updateWorkout);

router.delete("/:id", protectRoute, workoutMutationLimiter, deleteWorkout);

module.exports = router;

