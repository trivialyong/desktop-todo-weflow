import base64
from pathlib import Path
import tempfile
import unittest

from store import Store, ValidationError

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")


def draft(image_id="poster"):
    return {"id":image_id,"name":"会议海报.png","data":PNG}


class ImageStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name)/"tasks.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def test_images_round_trip_and_agent_edits_preserve_them(self):
        task = self.store.save_with_images({"title":"会议","source":"wechat","external_id":"message"},[draft()])
        self.assertEqual(task["images"],[{"id":"poster","name":"会议海报.png","mime":"image/png","size":len(PNG)}])
        self.assertEqual(Store(self.store.path).get_image("poster")["data"],PNG)
        self.store.upsert_many([{"source":"wechat","external_id":"message","title":"改期会议"}])
        self.assertEqual(self.store.get(task["id"])["images"],task["images"])
        self.assertEqual(self.store.list()[0]["images"],task["images"])

    def test_failed_save_is_atomic_for_task_and_image_removals(self):
        task = self.store.save_with_images({"title":"会议"},[draft()])
        with self.assertRaises(ValidationError):
            self.store.save_with_images({"title":"不应保存"},[{"id":"broken","name":"bad","data":b"not an image"}],task["id"],task["updated_at"])
        self.assertEqual(self.store.get(task["id"])["title"],"会议")
        self.assertEqual(self.store.get_image("poster")["data"],PNG)
        with self.assertRaises(ValidationError):
            self.store.save_with_images({"title":"全新任务"},[{"id":"broken","data":b"bad"}])
        self.assertEqual(len(self.store.list()),1)

    def test_stale_editor_cannot_remove_images(self):
        task = self.store.save_with_images({"title":"会议"},[draft()])
        self.store.update(task["id"],{"description":"Agent 更新"})
        with self.assertRaises(ValidationError):
            self.store.save_with_images({"title":"过期窗口"},[],task["id"],task["updated_at"])
        self.assertEqual(len(self.store.get(task["id"])["images"]),1)

    def test_remove_image_and_soft_delete_restore(self):
        task = self.store.save_with_images({"title":"会议"},[draft(),draft("second")])
        task = self.store.save_with_images({},[task["images"][1]],task["id"],task["updated_at"])
        with self.assertRaises(KeyError):
            self.store.get_image("poster")
        self.store.delete(task["id"])
        with self.assertRaises(KeyError):
            self.store.get_image("second")
        self.store.restore(task["id"])
        self.assertEqual(self.store.get_image("second")["data"],PNG)

    def test_cannot_claim_another_tasks_image_or_write_readonly_field(self):
        task = self.store.save_with_images({"title":"会议"},[draft()])
        with self.assertRaises(ValidationError):
            self.store.save_with_images({"title":"其他任务"},task["images"])
        self.assertEqual(len(self.store.list()),1)
        with self.assertRaises(ValidationError):
            self.store.update(task["id"],{"images":[]})

    def test_old_database_can_gain_attachments_without_recreating_tasks(self):
        task = self.store.create({"title":"旧任务","description":"旧内容"})
        self.store.set_setting("background_opacity",0.45)
        with self.store.connect() as db:
            db.execute("DROP TABLE task_images")  # Simulate the schema before attachments existed.
        task = Store(self.store.path).save_with_images({},[draft()],task["id"],task["updated_at"])
        self.assertEqual(task["description"],"旧内容")
        self.assertEqual(self.store.get_setting("background_opacity"),0.45)


if __name__=="__main__":
    unittest.main()
