from .shared import tootsFetchSettings
from .mastodon_base import readTootsFromFolder, writeTootsApiJson
from .Toot import Toot
from collections import OrderedDict

class TootForest(object):
    """
    A TootForest represents a collection of social media posts organized into thread structures.

    This class organizes individual posts (toots) into a hierarchical tree structure where:
    - 'Trunks' are top-level posts (posts that are not replies to themselves)
    - 'Children' are self-replies that form conversation threads

    The forest structure enables:
    - Thread visualization (showing posts and their reply chains)
    - Story organization (grouping related posts that form a narrative)
    - Proper ordering and serialization for API consumption

    A post qualifies as a 'self-reply' when it's a reply to another post by the same author,
    which is commonly used to create threaded content or longer narratives that exceed
    character limits on social media platforms.

    Attributes:
        trunks (list): List of Toot objects representing top-level posts (thread starters).
                      Each trunk may have children forming a thread.

    Example:
        # Load all toots from the default folder and organize into forest structure
        forest = TootForest.fromFolder()

        # Save the organized structure as API-ready JSON
        forest.saveApiJson()

        # Print a hierarchical text representation
        print(forest)
    """
    trunks = []

    @staticmethod
    def fromFolder(folder = tootsFetchSettings['folder']):
        """
        Load toots from a folder and construct a TootForest.

        This factory method reads all toots from the specified folder, filters them
        to only include posts containing links to the configured domain, and organizes
        them into a forest structure.

        Args:
            folder (str, optional): Path to the folder containing toot JSON files.
                                   Defaults to the configured folder from tootsFetchSettings.

        Returns:
            TootForest: A new TootForest instance containing the organized toots.

        Note:
            Only toots with links matching tootsFetchSettings['link'] are included.
            This typically filters for posts linking to a specific domain or path.
        """
        toots = Toot.loadFromFolder(folder)
        # Filter for posts that contain links to the configured domain
        toots = filter(lambda t: t.hasLinkTo(tootsFetchSettings['link']), toots)
        # toots = filter(lambda t: not t.hasHashtag('private'), toots)
        return TootForest(toots)

    def __init__(self, toots):
        """
        Initialize a TootForest by organizing toots into thread structures.

        This constructor processes a collection of toots and organizes them into a tree
        structure by identifying parent-child relationships through self-replies. The
        algorithm works as follows:

        1. Create a dictionary mapping toot IDs to toot objects for quick lookup
        2. For each toot, check if it's a self-reply (reply to the same author)
        3. If it's a self-reply and the parent exists, add it as a child to the parent
        4. Otherwise, add it as a trunk (top-level post)

        This creates a forest where:
        - Each trunk represents the start of a thread
        - Children are nested under their parent toots
        - Only self-replies are connected (replies to the same author)

        Args:
            toots (iterable): An iterable of Toot objects to organize into the forest.

        Example:
            >>> toots = [toot1, toot2, toot3]  # toot2 is a self-reply to toot1
            >>> forest = TootForest(toots)
            >>> len(forest.trunks)  # toot1 and toot3 are trunks, toot2 is a child
            2
        """
        self.trunks = []
        tootsDict = {t.getId(): t for t in toots}

        for toot in tootsDict.values():
            if toot.isSelfReply():
                if toot.getReplyToId() in tootsDict:
                    tootsDict[toot.getReplyToId()].addChild(toot)
                    continue
            self.trunks.append(toot)

    def __str__(self):
        """
        Generate a human-readable string representation of the forest.

        Creates a hierarchical text view of all toots in the forest, with indentation
        showing the thread structure. Each level of reply is indented with two spaces.

        Returns:
            str: A multi-line string showing the forest structure with:
                 - Username, datetime, and ID
                 - Hashtags prefixed with '#'
                 - Links prefixed with '▶'
                 - Content prefixed with '¶'
                 - Indentation showing reply depth

        Example output:
            user1, 2024-01-15 10:30:00, 123456
            # python, coding
            ▶ https://example.com/article
            ¶ This is the main post content

              user1, 2024-01-15 10:35:00, 123457
              # python
              ¶ This is a reply to the above post
        """
        def printLeafs(toots, i = 0):
            a = []
            for toot in toots:
                a.extend(["{}{}".format('  ' * i, l) for l in toot.toStringList()])
                a.append('')
                if toot.hasChildren():
                    a.extend(printLeafs(toot.getChildren(), i + 1))
            return a
        return '\n'.join(printLeafs(self.trunks))

    def asApiJson(self):
        """
        Convert the forest into API-ready JSON format.

        Transforms the forest structure into a dictionary suitable for API responses.
        For threaded posts (posts with children), this method:
        - Assigns a 'story' ID (the ID of the root post) to link related posts
        - Follows the chain of first children to create linear story progression
        - Includes all posts with their metadata in API dictionary format

        Returns:
            dict: A dictionary mapping toot IDs to their API representations.
                  Each value contains:
                  - url: Link to the referenced content
                  - hashtags: List of hashtags
                  - timestamp: Post creation time
                  - content: Post text
                  - account: Username
                  - display_name: User's display name
                  - avatar: User avatar URL
                  - media: List of media URLs
                  - source: Platform (mastodon.social, bluesky, etc.)
                  - story: Story ID (only for threaded posts)

        Note:
            For threads, only the FIRST child is followed at each level, creating
            a linear narrative. Additional children (branches) are not included.

        Example:
            >>> forest = TootForest.fromFolder()
            >>> api_data = forest.asApiJson()
            >>> print(api_data['123456']['story'])  # Story ID for a threaded post
            '123456'
        """
        apiJson = {};
        for toot in self.trunks:
            if toot.hasChildren():
                story = toot.getId()
                apiJson[story] = toot.asApiDict({'story': str(story)})
                while toot.hasChildren():
                    # ONLY FIRST CHILD
                    toot = toot.getChildren()[0]
                    apiJson[toot.getId()] = toot.asApiDict({'story': str(story)})
            else:
                apiJson[toot.getId()] = toot.asApiDict()

        return apiJson
    
    def rename_ids(self, data):
        """
        Transform toot IDs into sortable keys for proper story ordering.

        This method prepends sequence numbers to toot IDs to enable proper sorting
        of stories and their posts. The transformation allows stories to be sorted
        in reverse chronological order while maintaining correct post order within
        each story.

        The algorithm:
        1. Calculates the total length of each story (number of posts)
        2. Assigns each post a descending count within its story
        3. Creates composite keys: "story_id.count_tweet_id"

        This ensures that when sorted alphabetically:
        - Stories are ordered by their root post ID
        - Posts within a story maintain their sequential order
        - Later posts in a thread have lower counts (e.g., 3, 2, 1)

        Args:
            data (dict): Dictionary mapping toot IDs to their API representations.
                        Each value may contain a 'story' key for threaded posts.

        Returns:
            dict: New dictionary with composite keys in format "story_id.count_tweet_id".
                 The count starts from the story length and decrements for each post.

        Example:
            >>> data = {
            ...     '100': {'story': '100', 'content': 'First post'},
            ...     '101': {'story': '100', 'content': 'Second post'},
            ...     '102': {'content': 'Standalone post'}
            ... }
            >>> renamed = forest.rename_ids(data)
            >>> list(renamed.keys())
            ['100.2_100', '100.1_101', '102.1_102']
        """
        # Create a dictionary to store the count of each story ID
        story_counts = {}

        # Create a dictionary to store the length of each story
        story_lengths = {}

        # Calculate the length of each story before the loop
        for tweet_id, values in data.items():
            # Check if "story" key is present, otherwise use tweet_id as the story ID
            story_id = values.get("story", tweet_id)

            # Update the length of the story
            story_lengths[story_id] = story_lengths.get(story_id, 0) + 1

        # Iterate through the original dictionary and create a new one with modified keys
        result = {}
        for tweet_id, values in data.items():
            # Check if "story" key is present, otherwise use tweet_id as the story ID
            story_id = values.get("story", tweet_id)

            # Calculate the count as the difference between the length of the story and the current length
            count = story_lengths[story_id]
            story_lengths[story_id] = story_lengths[story_id] - 1

            # Create the new key in the format "story_id.count_tweet_id"
            new_key = f"{story_id}.{count}_{tweet_id}"
            result[new_key] = values

        return result
    
    def revert_ids(self, data):
        """
        Revert composite keys back to original toot IDs.

        This method reverses the transformation done by rename_ids(), extracting
        the original toot ID from composite keys. After sorting with renamed keys,
        this restores the original ID structure while preserving the sorted order.

        The transformation:
        - Input: "story_id.count_tweet_id" (e.g., "100.2_123")
        - Output: "tweet_id" (e.g., "123")

        Args:
            data (dict): Dictionary with composite keys in format "story_id.count_tweet_id".

        Returns:
            dict: New dictionary with original toot IDs as keys, maintaining the
                 sorted order from the input dictionary.

        Example:
            >>> sorted_data = OrderedDict([
            ...     ('100.2_100', {'content': 'First'}),
            ...     ('100.1_101', {'content': 'Second'})
            ... ])
            >>> reverted = forest.revert_ids(sorted_data)
            >>> list(reverted.keys())
            ['100', '101']  # Original IDs restored, sorted order preserved
        """
        # Iterate through the dictionary and create a new one with reverted keys
        result = {}
        for key, values in data.items():
            # Split the key into story_id.count_tweet_id
            parts = key.split('_')

            # Extract the tweet_id from the second part
            tweet_id = parts[1]

            # Create the new key with the original tweet_id
            new_key = tweet_id
            result[new_key] = values

        return result


    def saveApiJson(self, file = tootsFetchSettings['file']):
        """
        Save the forest as sorted, API-ready JSON to a file.

        This method performs a complete transformation pipeline:
        1. Convert forest to API JSON format (asApiJson)
        2. Rename IDs to make them sortable (rename_ids)
        3. Sort in descending order (newest stories first)
        4. Revert IDs to original format (revert_ids)
        5. Write to JSON file

        The sorting ensures:
        - Stories appear in reverse chronological order (newest first)
        - Posts within each story maintain their sequential order
        - The final output has clean toot IDs despite complex sorting logic

        Args:
            file (str, optional): Path to the output JSON file.
                                 Defaults to the configured file from tootsFetchSettings.

        Side Effects:
            Writes a JSON file containing the sorted toots with their metadata.

        Example:
            >>> forest = TootForest.fromFolder()
            >>> forest.saveApiJson()  # Saves to default location
            >>> forest.saveApiJson('/custom/path/toots.json')  # Custom location
        """
        data = self.asApiJson()
        renamed_data = self.rename_ids(data)
        # Sort toots based on id in descending order
        sorted_toots = OrderedDict(sorted(renamed_data.items(), key=lambda x: x[0], reverse=True))
        final_toots = self.revert_ids(sorted_toots)

        writeTootsApiJson(final_toots, file)


# from .shared import tweetsFetchSettings
# from .mastodon_base import readTweetsFromFolder, writeTweetsApiJson
# from .Tweet import Tweet
# from collections import OrderedDict

# class TweetForest(object):
#     trunks = []

#     @staticmethod
#     def fromFolder(folder = tweetsFetchSettings['folder']):
#         tweets = Tweet.loadFromFolder(folder)
#         tweets = filter(lambda t: t.hasLinkTo(), tweets)
#         # tweets = filter(lambda t: not t.hasHashtag('private'), tweets)
#         return TweetForest(tweets)

#     def __init__(self, tweets):
#         self.trunks = []
#         tweetsDict = {t.getId(): t for t in tweets}

#         for tweet in tweetsDict.values():
#             if tweet.isSelfReply():
#                 if tweet.getReplyToId() in tweetsDict:
#                     tweetsDict[tweet.getReplyToId()].addChild(tweet)
#                     continue

#             self.trunks.append(tweet)

#     def __str__(self):
#         def printLeafs(tweets, i = 0):
#             a = []
#             for tweet in tweets:
#                 a.extend(["{}{}".format('  ' * i, l) for l in tweet.toStringList()])
#                 a.append('')
#                 if tweet.hasChildren():
#                     a.extend(printLeafs(tweet.getChildren(), i + 1))
#             return a
#         return '\n'.join(printLeafs(self.trunks))

#     def asApiJson(self):
#         apiJson = {};
#         for tweet in self.trunks:
#             if tweet.hasChildren():
#                 story = tweet.getId()
#                 apiJson[story] = tweet.asApiDict({'story': story})
#                 while tweet.hasChildren():
#                     # ONLY FIRST CHILD
#                     tweet = tweet.getChildren()[0]
#                     apiJson[tweet.getId()] = tweet.asApiDict({'story': story})
#             else:
#                 apiJson[tweet.getId()] = tweet.asApiDict()

#         return apiJson
    
#     def rename_ids(self, data):
#         # Create a dictionary to store the count of each story ID
#         story_counts = {}

#         # Create a dictionary to store the length of each story
#         story_lengths = {}

#         # Calculate the length of each story before the loop
#         for tweet_id, values in data.items():
#             # Check if "story" key is present, otherwise use tweet_id as the story ID
#             story_id = values.get("story", tweet_id)

#             # Update the length of the story
#             story_lengths[story_id] = story_lengths.get(story_id, 0) + 1

#         # Iterate through the original dictionary and create a new one with modified keys
#         result = {}
#         for tweet_id, values in data.items():
#             # Check if "story" key is present, otherwise use tweet_id as the story ID
#             story_id = values.get("story", tweet_id)

#             # Calculate the count as the difference between the length of the story and the current length
#             count = story_lengths[story_id]
#             story_lengths[story_id] = story_lengths[story_id] - 1

#             # Create the new key in the format "story_id.count_tweet_id"
#             new_key = f"{story_id}.{count}_{tweet_id}"
#             result[new_key] = values

#         return result
    
#     def revert_ids(self, data):
#         # Iterate through the dictionary and create a new one with reverted keys
#         result = {}
#         for key, values in data.items():
#             # Split the key into story_id.count_tweet_id
#             parts = key.split('_')

#             # Extract the tweet_id from the second part
#             tweet_id = parts[1]

#             # Create the new key with the original tweet_id
#             new_key = tweet_id
#             result[new_key] = values

#         return result

#     def saveApiJson(self, file = tweetsFetchSettings['file']):
#         data = self.asApiJson()
#         renamed_data = self.rename_ids(data)
#         # Sort tweets based on id in descending order
#         sorted_tweets = OrderedDict(sorted(renamed_data.items(), key=lambda x: x[0], reverse=True))
#         final_tweets = self.revert_ids(sorted_tweets)

#         writeTweetsApiJson(final_tweets, file)